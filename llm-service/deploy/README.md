# LLM service deployment

Raw manifests under this directory deploy the LLM service into namespace `logjedi`.

## Defaults

| Setting | Value |
|---------|--------|
| `LLM_PROVIDER` | `mock` (no API key required) |
| `LLM_API_KEY` | optional Secret `logjedi-llm-openai` |
| `CORS_ALLOW_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` (Vue console) |
| Seccomp | `Unconfined` (Kind/containerd + Python threads; prefer `RuntimeDefault` on hardened clusters that allow `clone`) |

```bash
kubectl apply -f llm-service/deploy/
kubectl -n logjedi get pods -l app=llm-service
```

## Enable OpenAI in the cluster

1. Create the Secret (do not commit the key):

   ```bash
   kubectl -n logjedi create secret generic logjedi-llm-openai \
     --from-literal=LLM_API_KEY="$LLM_API_KEY"
   ```

2. Switch the Deployment to OpenAI (Secret is already referenced as optional):

   ```bash
   kubectl -n logjedi set env deploy/llm-service \
     LLM_PROVIDER=openai \
     OPENAI_MODEL_ID=gpt-4o
   kubectl -n logjedi rollout status deploy/llm-service
   ```

3. Verify:

   ```bash
   kubectl -n logjedi port-forward svc/llm-service 8000:8000
   curl -s http://127.0.0.1:8000/health
   # Trigger a failing workload, then:
   curl -s http://127.0.0.1:8000/analyses?limit=5
   ```

You should see a non-mock `summary` / `root_cause` (not “Mock analysis…”).

## Switch back to mock

```bash
kubectl -n logjedi set env deploy/llm-service LLM_PROVIDER=mock
```

## Build / reload image (kind)

```bash
# from repo root (k8s_LogJedi)
make docker-build-llm
kind load docker-image logjedi-llm-service:latest --name logjedi
kubectl -n logjedi rollout restart deploy/llm-service
```
