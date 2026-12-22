# SafeCart (Twiggy Genie)

A food ordering system that an AI assistant can use safely.
**Core rule:** *the AI suggests, your code decides.*

## Architecture
Both the REST API and the MCP server (/mcp) call the same service layer and deterministic rule engine, so no route can bypass a safety check.

## Status
- [x] Phase 1 (Day 1): Repo structure, .env.example, and documentation stubs
- [ ] Phase 1 (Day 2): Neon DB, SQLAlchemy models, and Alembic migration
- [ ] Phase 1 (Day 3): Idempotent seed.py (120 restaurants, 3,000 dishes)

## Local Setup
1. Copy .env.example to .env and fill in your values.
2. Create and activate the backend virtual environment inside ackend/.
## ETA Assumption
ETA = prep_time + travel_time, where 	ravel_time is computed from the Haversine distance between the user's location and the restaurant divided by an assumed average delivery speed of **25 km/h** (minimum 5 minutes).
