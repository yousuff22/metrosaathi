# MetroSaathi (मेट्रोसाथी)

**Door-to-door Pune Metro trips, in Marathi, Hindi or English, powered by Gemini.**

MetroSaathi plans the whole commute: the walk, feeder bus, shared auto or pooled cab to the station, the metro ride and interchange, and the last mile out. It shows coach-by-coach crowding, fair fares and late-night options, and turns rider reports into complaints routed to the right office.

Built for **Build with Gemini: Pune Metro Edition** (GDG Pune DevFest 2026), **Urban Mobility** track.

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

- **Live app:** _add your Cloud Run URL_
- **Demo video:** _add your video link_

| Home | Route choices | Trip plan | Coach crowding |
| --- | --- | --- | --- |
| ![Home](docs/screenshots/1-home.png) | ![Routes](docs/screenshots/2-routes.png) | ![Trip](docs/screenshots/3-trip.png) | ![Live trip](docs/screenshots/4-live-crowd.png) |
| **Cab pooling** | **Station: buses, autos, trains** | **Marathi, step-free** | **Insights for planners** |
| ![Pool](docs/screenshots/5-pool.png) | ![Station](docs/screenshots/6-station.png) | ![Marathi](docs/screenshots/7-marathi.png) | ![Insights](docs/screenshots/8-insights.png) |

---

## The problem

Pune Metro carried about 1.96 lakh riders a day by December 2025, against a forecast of more than 6 lakh. Riders blame the trip to and from the station: feeder buses with irregular timings, autos that refuse short trips or overcharge, nothing to ride after about 10:30 pm, offices 1 to 3 km from stations, and a two-QR-code ticket when changing between the Pink Line and the Maha Metro lines. Trip apps are typed and English-first, and none plans the first mile, last mile, crowding and late-night travel together.

## What it does

**For riders**

- **Ask in your own words**, typed or spoken: _"ब्लू रिज वरून कोथरूडला संध्याकाळी 7 च्या आधी"_. One follow-up question if a place is missing.
- **Up to five route choices:** Recommended, Cheapest, Fastest, Shared ride, PMPML bus only, each with every leg, time and fare, including the second QR code at Civil Court.
- **Crowd insight:** how full each of the train's 3 coaches is, which end of the platform to wait at, quieter times, and rider crowd reports.
- **Cab and auto pooling:** split one fare with 2 riders going the same way, with a women-only option.
- **PMPML and government transport:** feeder routes, a bus-only option, live bus tracking in Google Maps, MSRTC bus stands, suburban railway stations and the airport feeder.
- **Local autos and shared rickshaws:** auto stands, shared six-seater autos, cab pick-up points and a fair fare check.
- **Any address, with a map:** tap "Use my location" or type a real address (autocomplete from OpenStreetMap) or just say it; the trip is planned from the nearest metro stations and drawn on a map with the metro stops, auto/taxi stands and bus stops.
- **Late-night mode and step-free routes**, a step-by-step trip guide, trip sharing and a 112 button.
- **Report a problem** with a photo, voice or text in any language; it is sorted, written up in English and Marathi, and routed to Maha Metro, PMRDA, PMPML, the city corporation, or the RTO and traffic police.

**For planners:** trips planned, languages used, crowd and problem hotspots, pooled rides and money saved, and shuttle demand by area and half-hour.

## How Gemini is used

Gemini understands what the rider means, decides which facts it needs, calls our tools for them through **function calling**, and answers in the rider's language. The backend owns the facts; Gemini never guesses a timing or fare.

| Tool | What it returns |
| --- | --- |
| `find_place` | Places and stations matching a name in English, Marathi or Hindi |
| `plan_trip` | Up to five door-to-door options with legs, times, fares and warnings |
| `crowd_forecast` | Coach-by-coach crowding and the least crowded coach |
| `fare_check` | Fair metered auto, shared seat, pooled cab and app cab prices |
| `station_info` | Next trains, facilities, feeders, autos and connections |

Gemini also reads **photos and notes** in problem reports and returns structured JSON (issue, severity, language) with complaints in English and Marathi.

Every answer shows its tool calls under **"How MetroSaathi planned this"**, so riders and judges can see exactly what Gemini did.

Without a Gemini key the app runs in **demo mode**: the same tools are called by a rule-based parser, so everything still works offline.

## Architecture

```mermaid
flowchart TD
  R["Rider<br/>voice or text: Marathi, Hindi, English"] --> W["Web app<br/>frontend/index.html"]
  W -->|/api| B["FastAPI backend on Cloud Run"]
  B <-->|function calling| G["Gemini<br/>(API key or Vertex AI)"]
  B --> T["Trip engine<br/>routes, last mile, fares, crowding"]
  T --> DATA[("data/metro.json<br/>stations, lines, feeders, autos")]
  B --> FS[("Firestore<br/>reports, pools, usage counts")]
  FS --> I["Insights for planners"]
```

```mermaid
sequenceDiagram
  participant R as Rider
  participant B as Backend
  participant G as Gemini
  participant T as Tools
  R->>B: "Blue Ridge to Kothrud before 7 pm"
  B->>G: message + system prompt + tools
  G->>T: find_place("Blue Ridge"), find_place("Kothrud")
  G->>T: plan_trip(blueridge, kothrud, 19:00, arrive_by)
  G->>T: crowd_forecast(hinjewadi, 17:53)
  G-->>B: answer in the rider's language
  B-->>R: reply + five route options + tool trace
```

## Project structure

```
metrosaathi/
├── frontend/index.html        # the whole web app (works offline too)
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI routes; also serves the web app
│   │   ├── agent.py           # Gemini agent, tools, demo-mode fallback
│   │   ├── engine.py          # trip planner: routes, last mile, fares, crowding
│   │   ├── nlu.py             # language detection, place and time parsing
│   │   ├── reports.py         # photo/voice reports with Gemini structured output
│   │   ├── store.py           # Firestore or in-memory storage
│   │   └── data.py            # loads data/metro.json
│   ├── data/metro.json        # stations, lines, places, feeders, autos (demo data)
│   └── tests/                 # engine, API and Gemini tool-calling tests
├── Dockerfile
├── deploy.sh                  # one-command Cloud Run deploy
└── .github/workflows/ci.yml   # tests + Docker build on every push
```

## Run it locally

Needs Python 3.11 or newer.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env            # optional: add GEMINI_API_KEY
export $(grep -v '^#' .env | xargs) # load the settings
uvicorn app.main:app --reload
```

Open http://localhost:8000. The footer shows **Live: Gemini** when a key is set, or **Live API (demo mode)** without one. You can also open `frontend/index.html` directly in a browser to use the offline demo.

Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

## Configuration

| Variable | Purpose | Default |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini API key (Google AI Studio) | none: demo mode |
| `GOOGLE_GENAI_USE_VERTEXAI` | Use Gemini on Vertex AI instead of a key | `false` |
| `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | Vertex AI project and region | none |
| `GEMINI_MODEL` | Any Gemini model with function calling | `gemini-3.5-flash` |
| `USE_FIRESTORE` | Store reports and counts in Firestore | `false` (memory) |
| `CORS_ORIGINS` | Allowed origins if the frontend is hosted elsewhere | `*` |

## API

Interactive docs at `/docs` when the server is running.

| Method | Path | What it does |
| --- | --- | --- |
| `GET` | `/api/health` | Status and whether Gemini is active |
| `POST` | `/api/ask` | Free-text trip request in any language → reply, options, tool trace |
| `POST` | `/api/plan` | Plan between two known place ids |
| `GET` | `/api/stations/{id}` | Next trains, crowding, facilities, feeders, autos, connections |
| `GET` | `/api/fare?km=&time=` | Fair fare check |
| `POST` | `/api/pool` | Match riders and split the fare (simulated matching) |
| `POST` | `/api/report` | Analyse a photo/voice/text report and route it |
| `GET` | `/api/insights` | Usage counts and problem hotspots |

Example:

```bash
curl -s localhost:8000/api/ask -H 'Content-Type: application/json' \
  -d '{"q": "Blue Ridge to Kothrud before 7 pm", "now": "16:00"}' | python -m json.tool
```

## Tests

```bash
cd backend && pytest -q
```

19 tests cover the trip engine, every API route, and the **Gemini function-calling loop**, which runs against a scripted fake Gemini server to check that Gemini's calls reach the tools and the plan comes back.

## Deploy to Google Cloud Run

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
./deploy.sh              # Gemini on Vertex AI, using the service account
# or
./deploy.sh --api-key    # Gemini API key from Secret Manager secret "gemini-api-key"
```

The script enables the needed services, builds the container from source, deploys to `asia-south1` (Mumbai) with scale-to-zero, and prints the live URL. For Firestore, create a database once in the console (Native mode). For the `--api-key` option, first run:

```bash
printf '%s' "YOUR_KEY" | gcloud secrets create gemini-api-key --data-file=-
```

## Data and limits

- Stations, lines and interchanges follow Pune Metro's Purple, Aqua and Pink lines. **Timings, frequencies, fares, crowd levels, shared-auto areas and Insights numbers are simplified demo values, not official data.**
- Pool matching is simulated; a real service needs verified sign-up and enough riders per station.
- Next steps: live PMPML GTFS positions, Maha Metro gate counts for real crowding, a shuttle pilot at one Hinjewadi station, and the single-QR ticket once it launches.

## Team

- _Your name_, backend and Google Cloud deployment
- _Team members and roles_

## License

MIT, see [LICENSE](LICENSE).
