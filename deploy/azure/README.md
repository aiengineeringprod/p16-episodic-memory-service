# Azure deployment (template only; not deployed or verified)

`main.bicep` deploys the API and UI images to an **existing, secured** Azure Container Apps
environment. It grants the API's user-assigned identity AcrPull and Cognitive Services OpenAI
User. Nothing here was deployed or compiled during this project's verification: `az` and the Bicep
CLI were not available in this workspace. Treat it as a reviewed starting point, not as evidence.

## Known gap

The Azure embedder authenticates with `AZURE_OPENAI_API_KEY` (through LangChain). Managed-identity
token acquisition is **not implemented** in this slice, so the role assignment in the template is
ready for it but unused. Supply the key as a secret, or add a token provider before relying on
keyless access.

## Prerequisites (operator-owned)

- Resource group, VNet-integrated Container Apps environment and Azure Container Registry.
- Azure Database for PostgreSQL Flexible Server 16 with a dedicated database and user, and the
  `vector` extension allow-listed and created (`CREATE EXTENSION vector`).
- An Azure OpenAI account with an **embedding** deployment. Set `openAiDeployment` to its name.

## Build and deploy (outline)

```sh
az acr build --registry "$ACR" --image "p16-api:$TAG" --file backend/Dockerfile backend
az acr build --registry "$ACR" --image "p16-ui:$TAG" --file frontend/Dockerfile frontend
az bicep build --file deploy/azure/main.bicep
az deployment group what-if --resource-group "$RG" --template-file deploy/azure/main.bicep \
  --parameters @/secure/p16.parameters.json
```

Keep the parameter file outside source control. `authKeys` is a JSON string that maps a random
32+ character key to a principal. `databaseUrl` must use `ssl=require` and a URL-encoded password.
The API is stateless apart from PostgreSQL. The in-process concurrency limit
(`max_concurrent_operations`) applies per replica, so the template pins one replica.

## Verification still required before any cloud claim

Health and readiness; one embedded write and recall; the deadline behaviour under real latency;
a deliberate bad deployment name (expected `EMBEDDER_REJECTED`); OTLP trace export to your
collector; and a retention sweep in dry-run mode. Set Azure OpenAI quota and spend alerts
independently. The application's deadlines and retry limits are not billing controls.
