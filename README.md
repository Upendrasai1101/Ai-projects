---
title: "Panda AI Official"
emoji: "🐼"
colorFrom: "blue"
colorTo: "indigo"
sdk: "docker"
app_file: "app.py"
pinned: false
---

<div align="center">
  <img src="docs/panda-ai-banner.svg" alt="Panda AI V9 — search, documents and intelligent workspace" width="100%" />
</div>

# Panda AI V9

A portfolio-focused AI assistant built with **Python 3.12, Flask, HTML, CSS and JavaScript**. Panda AI combines conversational assistance, source-aware search, document analysis, conditional charts and maps, and an integrated workspace in a responsive interface.

> **Release status:** Local demo and automated regression validated. Public deployment, fresh live-provider response validation, dependency vulnerability scanning and cloud-database integration are not yet verified.

| Python | Frontend | Local storage | Automated tests |
|---|---|---|---|
| 3.12 | HTML / CSS / JavaScript | SQLite | **169/169 passed** |

## Features

| Capability | Description |
|---|---|
| Normal Chat | Conversational context with relevance-aware reference handling. |
| Live Search | Separate search-grounded answers, source evidence and uncertainty handling. Provider availability and terms apply. |
| Charts & Maps | On-request or context-appropriate visual results with evidence checks; unsupported visuals are skipped. |
| Document & image understanding | PDF, DOCX, XLSX, PPTX and supported images. Audio/video uploads and legacy XLS are not supported. |
| Media Explorer | Discover existing image, video and audio results; prompt-based media generation is not implemented. |
| Workspace tools | Tasks, drawing canvas, Notepad, Panda Mail, Study Buddy and Panda Orator. |
| Multi-user accounts | Guest entry, registration, sign-in, account-scoped conversations, feedback and optional personalized memory. |
| Admin dashboard | Account status, usage and provider outcome analytics with role-based access. |
| Responsive interface | Unified welcome screen, minimal composer, light/dark themes and reduced-motion support. |

## Project attribution

Developed by Upendra Sai Chaturvedula. Original creation was assisted by Claude Code; maintenance, security work, UI refinement, final implementation and testing were assisted by Codex and ChatGPT. Panda AI integrates third-party models rather than training a foundation model from scratch. Standalone project-identity questions use the same local attribution in Normal and Live modes.

## Architecture

```mermaid
flowchart LR
    UI[Responsive browser UI] --> API[Flask request routing]
    API --> AUTH[Identity and usage controls]
    AUTH --> CHAT[Chat and search logic]
    AUTH --> FILE[Document and image validation]
    AUTH --> TOOLS[Workspace and visual tools]
    AUTH --> STORE[(Local SQLite)]
    CHAT --> MODELS[Configured model and search adapters]
    FILE --> MODELS
    TOOLS --> STORE
    CHAT --> STORE
    STORE -. optional adapter not integrated .-> PG[(PostgreSQL)]
```

Registered users have scoped conversation history and account metadata. Guest chat context and the current Canvas store are bounded, process-local state. Temporary files are validated before parsing and removed after processing. External provider requests are not part of offline verification.

## Repository structure

```text
panda_ai/
├── app.py                    # Flask entry point and chat/search routing
├── accounts.py               # Authentication, quota enforcement and storage
├── admin_access.py           # Local explicit admin management
├── model_config.py           # Model selection and structured output contracts
├── search_tool.py            # Search and source retrieval
├── file_processor.py         # Document and image processing
├── image_evidence.py         # Geometric image evidence
├── visual_requests.py        # Visual intent handling
├── charts_handler.py         # Chart validation and rendering data
├── maps_handler.py           # Map resolution
├── canvas_handler.py         # Owner-scoped temporary drawings
├── memory.py / user_profile.py # Profile and memory handling
├── media_generator.py        # Media discovery
├── modules/                  # Mail, Pad and Study tools
├── index.html / script.js    # V9 interface and frontend behavior
├── static/js/canvas.js       # Drawing board
├── docs/panda-ai-banner.svg  # Original animated project banner
├── requirements.txt          # Direct dependency versions
├── Dockerfile / .dockerignore # Container configuration (build unverified)
├── sync_to_hf.yml             # Disabled sync template; review required
├── test_*.py                  # Offline regression suite
└── RELEASE_READINESS.md      # Validation evidence and release gates
```

## Local validation

The automated suite uses local test fixtures and mock provider responses. Run it from an existing local development environment:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -q
node --check script.js
node --check static/js/canvas.js
.\.venv\Scripts\python.exe -m pip check
```

- **169/169 automated tests passed** at the V9 maintenance checkpoint.
- Desktop and 390px mobile viewport inspected in the browser.
- JavaScript syntax and installed dependency consistency passed.
- A dependency consistency check does **not** constitute a vulnerability scan.

## Security and privacy

- Password hashes and expiring session tokens; no plaintext passwords stored by the account module.
- Account-scoped data and role-based admin authorization.
- Daily primary question caps: guest 10, user 30, admin 100 by default. Secondary routes and guest request limits are separately protected.
- Atomic quota updates, bounded upload processing and owner-scoped Tasks/Canvas access.
- Sensitive runtime files must never be committed or included in container builds. The sync template is intentionally disabled and excludes private data.
- Responses can be inaccurate; verify important information independently.

## Known limitations and release gates

- Actual live search and model quality depend on configured service availability and verified source evidence; offline tests do not guarantee live accuracy.
- PostgreSQL adapter exists, but external database integration has not been tested. Local SQLite data is not a production-cloud backup plan. Synthetic restart recovery has been verified; no remote database connection has been tested.
- Multi-worker behavior of process-local state and provider tracking remains unverified.
- Docker build, complete dependency vulnerability audit and deployment workflow execution remain pending.
- Prompt-based image/audio/video generation is intentionally out of scope.
- Weather and browser speech features depend on browser permissions and service availability.

See [release readiness](RELEASE_READINESS.md) for detailed status. No public release is claimed until those gates are resolved.
