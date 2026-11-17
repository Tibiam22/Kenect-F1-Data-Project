# Reconstruction notice

This project was reconstructed from the prior conversation because the original
cloud filesystem was unavailable.

It is not a byte-for-byte export of the original project. File organization,
implementation details, and tests differ. Run the included tests and perform
real-game validation before relying on results.

Not recovered:
- Original Kenect car image and generated image files.
- Original screenshots and videos.
- Original SQLite databases or raw telemetry recordings.
- Exact original source history and original 50-test suite.

A generic SVG placeholder is included. The host page supports selecting your own
car artwork.

Current implementation:
- Python, SQLite, standard-library HTTP server, JavaScript, HTML, CSS and SVG.
- Eight-minute attempts and game-selected racing teams.
- Raw capture/replay, SQL metrics, session analysis and printable reports.
- Optional read-only LAN listener.

Still future work:
- PostgreSQL migration and explicit sector tables.
- FastAPI/SSE.
- Official tie-policy decision and corresponding SQL ranking views.
- CSV export.
- Distance-aligned driving analysis and automatic email delivery.

No existing cloud files, GitHub files, or local project folders were overwritten.
