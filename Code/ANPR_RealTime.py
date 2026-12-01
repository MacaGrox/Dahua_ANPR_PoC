import re
import requests
from requests.auth import HTTPDigestAuth

# =========================
# Dahua Configuration
# =========================
DEVICE_IP = "10.220.185.143"
USERNAME = "mosaic"
PASSWORD = "mosaic"
CHANNEL = 1

# =========================
# HTTP CGI Event Stream API
# =========================
URL = f"http://{DEVICE_IP}/cgi-bin/snapManager.cgi"

PARAMS = {
    "action": "attachFileProc",
    "channel": CHANNEL,
    "heartbeat": 5,
    "Flags[0]": "Event",
    "Events": "[TrafficJunction]",
}


def parse_event(text: str) -> dict:
    """Parse Dahua key=value event text into an indexed dictionary."""
    events = {}

    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)

        # Match lines formatted as: Events[0].TrafficCar.PlateNumber=XK666L
        match = re.match(r"Events\[(\d+)\]\.(.+)", key)
        if not match:
            continue

        index = int(match.group(1))
        field = match.group(2)

        events.setdefault(index, {})
        events[index][field] = value

    return events


def process_event(text: str):
    """Filter TrafficJunction events and print recognized vehicle details."""
    events = parse_event(text)

    for _, event in events.items():
        if event.get("EventBaseInfo.Code") != "TrafficJunction":
            continue

        plate = event.get("TrafficCar.PlateNumber", "")
        if not plate or plate == "Unknown":
            continue

        print("\n==============================")
        print("ANPR EVENT")
        print("==============================")
        print(f"Plate        : {plate}")
        print(f"Plate Color  : {event.get('TrafficCar.PlateColor', 'Unknown')}")
        print(f"Vehicle Color: {event.get('TrafficCar.VehicleColor', 'Unknown')}")
        print(f"Country      : {event.get('TrafficCar.Country', 'Unknown')}")
        print(f"Speed        : {event.get('TrafficCar.Speed', 'Unknown')}")
        print(f"RecNo        : {event.get('TrafficCar.RecNo', 'Unknown')}")
        print(f"Lane         : {event.get('Lane', 'Unknown')}")
        print(f"Trigger Type : {event.get('TriggerType', 'Unknown')}")
        print("==============================\n")


def extract_boundary(content_type: str) -> bytes:
    """Extract the multipart boundary string from the HTTP Content-Type header."""
    match = re.search(r'boundary="?([^";]+)"?', content_type)
    if not match:
        raise RuntimeError(f"Could not find multipart boundary: {content_type}")
    return match.group(1).encode()


def main():
    print(f"[*] Connecting to ANPR camera: {DEVICE_IP}")
    print("[*] Waiting for live TrafficJunction events (Press Ctrl+C to stop)...\n")

    try:
        with requests.get(
            URL,
            params=PARAMS,
            auth=HTTPDigestAuth(USERNAME, PASSWORD),
            stream=True,
            timeout=(10, None),
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            print(f"[+] Connected. Content-Type: {content_type}")

            boundary = extract_boundary(content_type)
            buffer = b""

            for chunk in response.iter_content(chunk_size=4096):
                if not chunk:
                    continue

                buffer += chunk

                while True:
                    # 1. Locate the next multipart boundary marker (--boundary)
                    boundary_pos = buffer.find(b"--" + boundary)
                    if boundary_pos == -1:
                        break

                    # Check if the stream closing marker (--boundary--) was reached
                    after_boundary = boundary_pos + len(boundary) + 2
                    if buffer[after_boundary : after_boundary + 2] == b"--":
                        return

                    # 2. Locate the end of the part's HTTP headers (\r\n\r\n)
                    header_end = buffer.find(b"\r\n\r\n", after_boundary)
                    if header_end == -1:
                        break  # Wait for more chunks until headers are complete

                    headers = buffer[after_boundary:header_end].decode(
                        "iso-8859-1", errors="replace"
                    )

                    # 3. Parse Content-Length to know the exact byte size of the payload
                    length_match = re.search(
                        r"Content-Length:\s*(\d+)", headers, re.IGNORECASE
                    )
                    if not length_match:
                        buffer = buffer[header_end + 4 :]
                        continue

                    content_length = int(length_match.group(1))
                    body_start = header_end + 4
                    body_end = body_start + content_length

                    # 4. Wait until the entire payload body has arrived in the buffer
                    if len(buffer) < body_end:
                        break

                    body = buffer[body_start:body_end]

                    # Advance the buffer past the processed part
                    buffer = buffer[body_end:]
                    if buffer.startswith(b"\r\n"):
                        buffer = buffer[2:]

                    # 5. Process text/plain event blocks and ignore Heartbeat messages
                    if "content-type: text/plain" in headers.lower():
                        text = body.decode("utf-8", errors="replace")
                        if text.strip() != "Heartbeat":
                            process_event(text)

    except KeyboardInterrupt:
        print("\n[*] Stream stopped by user.")
    except Exception as e:
        print(f"[-] Stream error: {e}")


if __name__ == "__main__":
    main()
