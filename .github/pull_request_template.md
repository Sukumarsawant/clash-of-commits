## Summary

<!-- Briefly describe what this PR changes and why. -->

## Type of Change

- [ ] Bug fix
- [ ] New feature / agent capability
- [ ] Game data / tactics update (`data/`)
- [ ] Documentation / tests

## Checklist

- [ ] `cd backend && pytest -v` passes with no API keys
- [ ] `cd frontend && npm run lint && npm run build` passes
- [ ] Changes in `backend/app/schemas.py` are mirrored in `frontend/lib/types.ts` (if applicable)
- [ ] No secrets, `.env`, or personal player data included
- [ ] Adheres to decision-support-only policy (no game automation)
