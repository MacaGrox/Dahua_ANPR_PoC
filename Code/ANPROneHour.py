import csv
import ssl
from datetime import datetime, timedelta
from ftplib import FTP, FTP_TLS
from pathlib import Path
import requests
from requests.auth import HTTPDigestAuth

# =========================
# Device Configuration
# =========================
DEVICE_IP = "10.220.185.147"
USERNAME = "mosaic"
PASSWORD = "mosaic"
CHANNEL = 1
TIMEOUT = 10

# =========================
# FTPS Server Settings
# =========================
FTP_HOST = "192.168.255.10"
FTP_PORT = 21
FTP_USERNAME = "FTPPusher"
FTP_PASSWORD = "mosaic"
FTP_REMOTE_DIR = "/"

# Base API URL
BASE_URL = f"http://{DEVICE_IP}/cgi-bin/mediaFileFind.cgi"
AUTH = HTTPDigestAuth(USERNAME, PASSWORD)


def parse_dahua_response(text: str):
    """Parse Dahua multiline key=value response text into found count and item dicts."""
    found = 0
    items = {}
    # initialize

    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)  # cut, left is key, right are value

        if key == "found":
            found = int(
                value
            )  # camera will return a found=X to show how many cars this batch have, in the findNextFile. When 0 means no more results for cars
        elif key == "result":
            items["result"] = (
                value  # when we use factory.create, camera will return a result=12345, this is the token to gather the real information
            )
        else:
            # Match indexed fields such as: items[0].Summary.TrafficCar.PlateNumber
            # Formatts are like: "items[0].Summary.TrafficCar.PlateNumber"
            if key.startswith("items[") and "]." in key:
                # cut according to ] and put the left part which is "items[" into left_part and thesummary and so as field
                left_part, field = key.split("].", 1)

                # cut it with the [ and see it as a dictionary, take the 1 place out from the "items[0" which is the number, and tranlate into an index
                index = int(left_part.split("[")[1])

                # if there is no dic, make a default one
                if index not in items:
                    items[index] = {}

                # save the index
                items[index][field] = value

    return found, items


def get_camera_time() -> datetime:
    """Fetch the camera's internal clock to prevent HTTP 400 'future time' errors."""
    url = f"http://{DEVICE_IP}/cgi-bin/global.cgi?action=getCurrentTime"  # get the current time
    try:
        resp = requests.get(url, auth=AUTH, timeout=5)  # use the DigestAUTH
        if resp.status_code == 200 and "result=" in resp.text:
            time_str = resp.text.strip().split("=", 1)[
                1
            ]  # example return: result=2026-11-03 16:50:00\r\n
            cam_time = datetime.strptime(
                time_str, "%Y-%m-%d %H:%M:%S"
            )  # use string parse time, change string into the times
            print(f"[*] Device system time synced: {cam_time}")
            return cam_time
    except requests.RequestException:
        pass

    pc_time = datetime.now()
    print(f"[!] Could not fetch device time, falling back to PC time: {pc_time}")
    return pc_time


def create_finder() -> str:
    """Step 1: Create a media file search session and return its ObjectID."""
    resp = requests.get(f"{BASE_URL}?action=factory.create", auth=AUTH, timeout=TIMEOUT)
    resp.raise_for_status()

    _, parsed = parse_dahua_response(resp.text)
    object_id = parsed.get("result", "")
    return object_id


def start_search(object_id: str, start_str: str, end_str: str):
    """Step 2: Register the 1-hour search condition on the camera."""
    # Encode spaces as %20 while keeping colons (:) intact for Dahua CGI compatibility
    start_encoded = start_str.replace(" ", "%20")
    end_encoded = end_str.replace(" ", "%20")

    query_url = (
        f"{BASE_URL}?action=findFile"
        f"&object={object_id}"
        f"&condition.Channel={CHANNEL}"
        f"&condition.StartTime={start_encoded}"
        f"&condition.EndTime={end_encoded}"
    )
    print(f"[*] Requesting URL: {query_url}")

    resp = requests.get(query_url, auth=AUTH, timeout=TIMEOUT)
    resp.raise_for_status()


def fetch_all_records(object_id: str) -> list:
    """Step 3: Fetch found vehicle records in batches of 100 and filter valid plates."""
    all_records = []

    while True:
        params = {
            "action": "findNextFile",
            "object": object_id,
            "count": 100,
        }
        resp = requests.get(BASE_URL, params=params, auth=AUTH, timeout=TIMEOUT)
        resp.raise_for_status()

        found_count, items = parse_dahua_response(resp.text)
        if found_count == 0:
            break

        for i in range(found_count):
            record = items.get(i, {})
            plate = record.get("Summary.TrafficCar.PlateNumber", "Unknown")
            color = record.get("Summary.TrafficCar.PlateColor", "Unknown")
            speed = record.get("Summary.TrafficCar.Speed", "0")
            rec_time = record.get("StartTime", "Unknown")

            # Filter out unrecognized or empty plates
            if plate and plate != "Unknown":
                all_records.append(
                    {
                        "Time": rec_time,
                        "Plate Number": plate,
                        "Plate Color": color,
                        "Speed (km/h)": speed,
                    }
                )

        print(f"[*] Fetched batch of {found_count} raw records...")

    return all_records


def close_finder(object_id: str):
    """Step 4 & 5: Safely close and destroy the camera search session."""
    try:
        requests.get(
            f"{BASE_URL}?action=close&object={object_id}",
            auth=AUTH,
            timeout=TIMEOUT,
        )
        requests.get(
            f"{BASE_URL}?action=destroy&object={object_id}",
            auth=AUTH,
            timeout=TIMEOUT,
        )
        print("[*] Database search session safely released.")
    except requests.RequestException as e:
        print(f"[!] Failed to release session {object_id}: {e}")


def export_csv(records: list, now: datetime) -> Path:
    """Write valid ANPR records into a semicolon-separated UTF-8 BOM CSV file, as the formaat that clients needs"""
    csv_path = Path(f"ANPR_Records_{now.strftime('%Y%m%d_%H%M%S')}.csv")
    fieldnames = ["Time", "Plate Number", "Plate Color", "Speed (km/h)"]

    with csv_path.open(mode="w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        writer.writerows(records)

    print(f"[+] Saved {len(records)} valid plate records to {csv_path.name}")
    return csv_path


class ReusedSessionFTP_TLS(FTP_TLS):
    """Custom FTP_TLS subclass that reuses the control channel's SSL session for the data channel.

    Prevents FileZilla/enterprise FTPS servers from rejecting transfers with
    error 425 data rejections.
    """

    def ntransfercmd(self, cmd, rest=None):
        conn, size = FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,
            )
        return conn, size


def upload_to_ftp(local_file: Path):
    """Upload the generated CSV file to the FTPS server over an encrypted data channel."""
    print(f"[FTPS] Uploading {local_file.name} to {FTP_HOST}:{FTP_PORT}...")

    try:
        context = ssl.create_default_context()
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

        with ReusedSessionFTP_TLS(context=context) as ftp:
            ftp.connect(FTP_HOST, FTP_PORT, timeout=30)
            ftp.login(FTP_USERNAME, FTP_PASSWORD)
            ftp.prot_p()
            ftp.set_pasv(True)
            ftp.cwd(FTP_REMOTE_DIR)

            with local_file.open("rb") as f:
                ftp.storbinary(f"STOR {local_file.name}", f)

        print("[FTPS] Upload successful.")
    except Exception as e:
        print(f"[FTPS] Upload failed: {e}")


def main():
    now = get_camera_time()
    start_time = now - timedelta(hours=1)
    start_str = start_time.strftime("%Y-%m-%d %H:%M:%S")
    end_str = now.strftime("%Y-%m-%d %H:%M:%S")

    print(f"[*] Extracting ANPR data from {start_str} to {end_str}...")

    object_id = ""
    try:
        object_id = create_finder()
        if not object_id:
            print("[-] Failed to create search session (Finder).")
            return

        print(f"[+] Created search session, ObjectID: {object_id}")

        start_search(object_id, start_str, end_str)
        records = fetch_all_records(object_id)

        if records:
            csv_file = export_csv(records, now)
            upload_to_ftp(csv_file)
        else:
            print("[-] No valid license plate records found within this time" " range.")

    except Exception as e:
        print(f"[-] Error during ANPR batch extraction: {e}")

    finally:
        if object_id:
            close_finder(object_id)


if __name__ == "__main__":
    main()
