# VoiceTwin frontend

Next.js 16 (App Router) + TypeScript + Tailwind 4 + [shadcn/ui](https://ui.shadcn.com) (Base UI primitives),
Zustand for the session token, TanStack Query for server state. Components come from the official shadcn
registry (`npx shadcn add …`); `.mcp.json` registers the shadcn MCP server so Claude Code can browse and add
components from the same registry.

```bash
cp .env.example .env.local     # NEXT_PUBLIC_API_URL, default http://localhost:8000
npm install
npm run dev                    # http://localhost:3000
```

## End-to-end tests
`e2e/app.spec.ts` drives every page and control against the real stack (API on :8000 with Postgres, Redis,
both TTS workers and a Groq key; `npm run build && npm start` on :3000). Chromium's fake microphone is used,
so recorded takes are a test tone and are expected to be rejected; a LibriSpeech clip is uploaded for the
accepted sample.

```bash
npx playwright test --trace off
```
