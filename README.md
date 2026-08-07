# LogSage Full

Monorepo for **k8s LogJedi** — an AI SRE sidekick for Kubernetes.

- **[k8s_LogJedi/](k8s_LogJedi/)** – Go operator + Python FastAPI LLM service, Helm chart, docs, CI  
  Start here for install, config tables, providers, and runbook: [`k8s_LogJedi/README.md`](k8s_LogJedi/README.md)
- **[k8s_LogJediUI/](k8s_LogJediUI/)** – Landing site + live analysis console (Vue 3 + Vite)

## Quick local loop

```bash
cd k8s_LogJedi
make dev-full                                    # Kind + mock LLM + failing sample
kubectl -n logjedi port-forward svc/llm-service 8000:8000

# optional: real OpenAI (Secret + LLM_PROVIDER=openai) — see k8s_LogJedi/llm-service/deploy/README.md

# in another terminal
cd ../k8s_LogJediUI
npm install && npm run dev
# open http://localhost:5173/console
```

Usage, parameters, and troubleshooting live in **`k8s_LogJedi/README.md`** and **`k8s_LogJedi/RUNBOOK.md`**.
