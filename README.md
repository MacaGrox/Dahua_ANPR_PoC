# Dahua Automatic Number Plate Recognition (ANPR) PoC

Python Proof of Concept (PoC) middleware developed during a Technical Informatics (*Technische Informatica*) internship at **Dahua Europe B.V.** (Zoetermeer, the Netherlands).  
Designed for a single-camera highway monitoring demonstration using a Dahua AI Intelligent Traffic Camera (`DHI-ITC952-AF3F-IR8`) paired with a Dahua Edge Storage Device, this repository provides two complementary CGI integration pipelines alongside the camera's native ITSAPI HTTP webhook push (`POST /NotificationInfo/TollgateInfo`).

---

## Key Features

- **1-Hour Historical Batch Extraction (`ANPROneHour.py`)**:
  - Synchronizes the query window with the Edge Storage Device's internal clock via `global.cgi?action=getCurrentTime` (with host PC fallback) to prevent `HTTP 400 Bad Request` future-time errors.
  - Executes the stateful 5-step `mediaFileFind.cgi` lifecycle (`factory.create` -> `findFile` -> paginated `findNextFile` in batches of 100 -> `close` -> `destroy` inside a `finally` block).
  - Filters out unrecognized (`Unknown` / empty) plates, exports a 4-column semicolon-separated UTF-8 BOM CSV (`Time;Plate Number;Plate Color;Speed (km/h)`), and uploads over encrypted FTPS (`PROT P`, `PASV`, `TLS 1.2` session resumption via `ReusedSessionFTP_TLS`).
- **Real-Time Event Streaming (`ANPR_RealTime.py`)**:
  - Maintains a persistent HTTP Digest connection (`stream=True`) to `snapManager.cgi?action=attachFileProc` (`heartbeat=5`, `Events=[TrafficJunction]`).
  - Reassembles fragmented 4096-byte TCP chunks via `--boundary` markers and `Content-Length` headers, ignores JPEG snapshots, 5-second `Heartbeat` packets, and `Unknown` plates, and prints live vehicle telemetry to the console immediately.

---

## Repository Structure

```text
Dahua_ANPR_PoC/
├── Code/
│   ├── ANPROneHour.py
│   └── ANPR_RealTime.py
├── Documentation/
│   ├── AppendixF_ANPR_Requirements_HaiLamLuo_1091181.xlsx
│   ├── AppendixG_ANPR_RiskAnalysis_HaiLamLuo_1091181.docx
│   ├── AppendixH_ANPROneHour_Flowchart_HaiLamLuo_1091181.drawio
│   ├── AppendixH_ANPROneHour_Flowchart_HaiLamLuo_1091181.jpg
│   ├── AppendixI_ANPRRealTime_Flowchart_HaiLamLuo_1091181.drawio
│   ├── AppendixI_ANPRRealTime_Flowchart_HaiLamLuo_1091181.jpg
│   ├── AppendixJ_ANPR_TestReport_RobustnessAnalysis_HaiLamLuo_1091181.docx
│   ├── 08_Handover_Manual_HaiLamLuo_1091181.docx
│   └── Demo_ANPROneHour_BatchRun.mp4
└── README.md
```
## Requirements

- **Python:** 3.10 or higher
- **External Dependency:** `requests>=2.31.0`

```bash
pip install requests
```
