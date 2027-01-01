# AudioAI production deployment

## Architecture and existing behavior

Windows CPU development stays unchanged. `requirements.txt`, `.env.example`,
`.env`, the settings class and all REST handlers keep their existing behavior.
The repository has a FastAPI app, one thread executor, an in-memory job repository,
FFmpeg preprocessing, Demucs separation and a subprocess-based yt-dlp downloader.
The current tests mock downloads and separation and need no GPU.

```text
git push main -> GitHub Actions standard Linux runner -> private GHCR image
                                                      |
                         optional PATCH to existing SaladCloud container group
                                                      |
client -> HTTPS Container Gateway -> IPv6 port 8888 -> FastAPI (one worker)
                                                      |
                            one background thread -> FFmpeg / Demucs / yt-dlp
```

Use **one replica and one Uvicorn worker**. Multiple instances do not share job
state or files. A restarted process loses all job records. More replicas cannot
provide correct failover for this version. Image updates cause interruption;
there is no guaranteed zero-downtime rollout. Finish active jobs before updating.

## Image and startup

The Dockerfile targets Linux AMD64 and uses Python 3.11 on Debian Bookworm.
Node.js 24 comes from the official Node image. Debian provides FFmpeg, FFprobe,
libsndfile, OpenMP and CA certificates. CUDA runtime libraries come from the
PyTorch wheels. No NVIDIA driver, systemd or privileged mode is installed.

PyTorch and TorchAudio use `2.5.1+cu118`, NumPy uses `1.26.4` and Demucs uses
`4.0.1`. A production constraints file protects those versions when the existing
requirements are installed. FastAPI, Uvicorn and other direct requirements retain
their existing pins. Dependency conflicts fail the build instead of silently
upgrading local requirements. Transitive dependencies are not fully locked;
base image tags and Node 24 patch versions can also change between builds.

Build layers install dependencies before copying the app. The build loads
`htdemucs_6s` on CPU, so model files are part of the image. It also runs `pip check`,
version and executable checks, imports TorchAudio, and runs the existing unit tests
in a separate validation stage. Tests and test-only packages stay out of the final
image. Build validation is a dependency of the final stage and cannot be skipped.

The non-root user `app` has UID/GID 10001. Its working directory is
`/opt/audioai/app`. Storage and model directories are writable by this user.
No local `.env`, audio data, credentials or local model cache is copied.
Do not mount an empty volume over `/var/opt/audioai/models`: it hides baked weights.

Startup checks directory permissions, binaries, CUDA availability, a small CUDA
operation, and offline CPU loading of the cached model. It logs the GPU name,
visible VRAM, CUDA and package versions. It exits with an error if CUDA or cache
is missing. The model is not held in the API process after validation: the existing
Demucs subprocess loads it for each job. Startup does not run full GPU separation.

Uvicorn starts with `exec`, one worker and IPv6 host `::`. Logs go to stdout/stderr.
SIGTERM reaches Uvicorn, which calls the existing worker shutdown handler.
`UVICORN_LOG_LEVEL` defaults to `info` and controls Uvicorn and application Python
logs in production. `UVICORN_GRACEFUL_SHUTDOWN_SECONDS`
defaults to 120. The existing worker waits for queued work and does not cancel
Demucs/download subprocesses. Platform termination deadlines can interrupt jobs;
the Uvicorn timeout does not guarantee completion of that background queue.

Build locally when Docker is available:

```sh
docker buildx build --platform linux/amd64 --load -t audioai:local .
docker run --rm --gpus all -p 8888:8888 audioai:local
```

The build needs network access for packages and Meta model downloads, several GB
of disk, and no GPU. Running the production entrypoint needs an NVIDIA GPU and
a compatible host driver. CUDA 11.8/PyTorch 2.5.1 is intended for the requested
Pascal GTX 1070/1070 Ti. Actual 8 GB separation performance and available VRAM
must be checked on SaladCloud. Some VRAM is reserved by the provider host.

## Production environment

These defaults are built into the image and match the existing settings names.
SaladCloud environment values override them. Do not upload your development `.env`.

```dotenv
APP_NAME=AudioAI
APP_VERSION=1.0.0
APP_HOST=::
APP_PORT=8888
STORAGE_PATH=/var/opt/audioai/storage
TORCH_HOME=/var/opt/audioai/models
DEMUCS_MODEL=htdemucs_6s
DEMUCS_DEVICE=cuda
DEMUCS_THREADS=6
DEMUCS_SEGMENT=7
MAX_UPLOAD_SIZE_MB=100
YOUTUBE_MAX_DURATION_SECONDS=900
YOUTUBE_MAX_DOWNLOAD_SIZE_MB=100
YOUTUBE_DOWNLOAD_TIMEOUT_SECONDS=300
```

Changing the model requires rebuilding its cache. Never change production to CPU
to hide a GPU allocation failure. Local CPU commands in README.md still work.

## GitHub Actions and private GHCR

1. Put the repository on GitHub with a `main` branch when ready. This change does
   not commit or push anything for you.
2. In repository Settings > Actions, enable Actions and allow the official actions
   used in `.github/workflows/docker-publish.yml`. Organization policy must allow
   `GITHUB_TOKEN` to write packages.
3. Leave the Actions variable `ENABLE_SALAD_DEPLOY` unset or set to `false`.
4. Push a code change to `main`, or run **Build and publish AudioAI** manually from
   `main`. The runner tests and builds before publishing.
5. Open the owner's Packages page. Confirm the image is private, is linked to this
   repository, and grants this repository Actions access if the package existed
   before this workflow.

The image is `ghcr.io/<lowercase-owner>/babs-audio-ai`. Tags are the full commit SHA
and `latest`. Deploy the SHA tag. Keep published SHA tags immutable by convention;
GHCR does not enforce that convention. Re-running an old commit also changes
`latest`, so verify the desired image before rerunning a historical workflow.

Publishing uses the short-lived `GITHUB_TOKEN`; no write PAT is needed. SaladCloud
must pull private images after the workflow ends, so it needs a separate read PAT.

Create a **personal access token (classic)** in GitHub Settings > Developer
settings > Personal access tokens. Select only `read:packages`, set an expiry, and
use an account that can read the package. Authorize organization SSO if required.
Do not grant write/delete packages or repository scopes unless your organization
specifically requires them. Rotate this token before expiry. Use your GitHub
username and this PAT as the GHCR registry login in SaladCloud.

Repository Settings > Secrets and variables > Actions:

| Kind | Name | Purpose |
| --- | --- | --- |
| Secret | `SALAD_API_KEY` | SaladCloud API key permitted to update the production group |
| Secret | `GHCR_USERNAME` | GitHub username for private registry pulls |
| Secret | `GHCR_READ_TOKEN` | Classic PAT with `read:packages` |
| Secret | `SALAD_GATEWAY_API_KEY` | Key for the authenticated Gateway health request |
| Variable | `SALAD_ORGANIZATION` | Organization URL slug, not display name |
| Variable | `SALAD_PROJECT` | Project URL slug |
| Variable | `SALAD_CONTAINER_GROUP` | Existing production group URL slug |
| Variable | `SALAD_GATEWAY_URL` | HTTPS Gateway origin, no trailing path |
| Variable | `ENABLE_SALAD_DEPLOY` | Exact string `true` enables automatic deployment; default disabled |

The Gateway key can be the same SaladCloud API key if it has the required access;
use the least privilege available. For an intentionally public Gateway, omit the
Gateway secret. The image update sends registry credentials again because they
may not be returned by GET. Credentials never become Docker build arguments,
image layers, artifacts or printed API response bodies.

## First Custom Container Group

After the first image is published, create a Custom Container Group in the
SaladCloud portal **once**, in the intended organization/project:

1. Select the exact image `ghcr.io/<owner>/babs-audio-ai:<full-commit-sha>`.
2. Configure private registry basic authentication with the GitHub username and
   read PAT. Use `ghcr.io` as the registry server if the form asks for it.
3. Choose 8 vCPU, 16 GB RAM, and a GTX 1070 or GTX 1070 Ti with 8 GB VRAM from
   the current GPU catalogue. Availability is not guaranteed. Select one replica;
   disable autoscaling and scheduled replica changes.
4. Keep the image entrypoint/command. Do not override it with `uvicorn`: this
   would bypass startup checks. Do not enable SSH, privileged mode or systemd.
5. Enable automatic start and the restart policy that restarts failed containers.
6. Set the environment above, or accept the image defaults. Do not add credentials
   as plain application environment variables unless required by the platform.
7. **Enable Container Gateway during group creation**, select HTTP port **8888**,
   and preferably enable Gateway authentication. Do not rely on adding a Gateway
   later to an existing group without one. The app must listen on IPv6 `::`.
   Use the generated HTTPS hostname; the public URL does not need `:8888`.
8. Configure the health probes below. Allow enough startup time for GPU and model
   verification. Review the estimated SaladCloud charges before starting.
9. Start the group, inspect logs and run an end-to-end separation test.
10. Save the group slugs and Gateway URL in GitHub variables. Configure secrets,
    then set `ENABLE_SALAD_DEPLOY=true` only when automatic updates are wanted.

Suggested HTTP probes on internal port 8888, path `/health`, scheme HTTP:

| Probe | Initial delay | Period | Timeout | Failure threshold | Success threshold |
| --- | --- | --- | --- | --- | --- |
| Startup | 10 s | 10 s | 5 s | 20 | 1 |
| Readiness | 0 s | 10 s | 5 s | 3 | 1 |
| Liveness | 30 s | 30 s | 5 s | 5 | 1 |

Probes run inside the platform, without the external Gateway authentication.
`/health` returns `{"status":"UP","service":"AudioAI"}`. Startup checks run
before this endpoint can serve. The endpoint does not inspect GPU utilization,
queue length, or disk capacity during operation. Tune probes after observing real
startup times. A model validation failure leaves the API unstarted.

## Optional YouTube cookies

Leave `YOUTUBE_COOKIES_ENABLED=false` and `YOUTUBE_COOKIES_BASE64` empty for anonymous downloads.
To enable authentication, deploy the updated image and set `YOUTUBE_COOKIES_ENABLED=true`
and `YOUTUBE_COOKIES_BASE64` to the single-line Base64 encoding of a Netscape cookies.txt
export scoped to youtube.com. Apply the new environment to the container group.
Base64 offers no encryption. Only use a trusted deployment with restricted access to
environment values. Never commit the file or value. All YouTube jobs share this account.
Each download uses a private temporary directory removed on success, error or timeout.
Invalid or missing configuration fails the YouTube job. Authentication does not guarantee
access or resolve rate limits. To disable, set the flag to false and remove the secret.

## Logs and REST checks

The production entrypoint also writes application Python logs, exception
tracebacks, Uvicorn startup/error logs and HTTP access logs to:

```text
/var/opt/audioai/storage/logs/audioai.log
```

HTTP logs include a generated request ID, method, path, query parameter names,
status, elapsed time, and redacted JSON request/response bodies. The request ID
is internal to the logs; no response header or API schema is changed. Only JSON
bodies up to 8192 bytes are inspected. Larger bodies are omitted, and audio,
multipart uploads and other binary bodies are represented only by byte counts.
Bodies are observed as the application consumes/sends them; logging does not
pre-read uploads or delay streaming responses. Request headers, cookies, query
values and audio contents are not logged. Common credential fields in JSON and
URL query strings are redacted. Avoid submitting sensitive data in arbitrary
JSON fields or URL paths; this is not a general-purpose secret detector.

Worker logs identify queued/started/completed/failed jobs by job ID, stage
transitions (DOWNLOADING, PREPROCESSING, SEPARATING, FINALIZING), durations,
YouTube download size and command start/completion/failure. A 202 HTTP response
means accepted, not completed; correlate its JSON jobId with worker events.

The path follows `STORAGE_PATH`. Files rotate at 10 MiB with five backups
(`audioai.log.1` through `.5`), approximately 60 MiB total. Logs still go to the
console. `UVICORN_LOG_LEVEL` controls the configured root and Uvicorn log levels.
This configuration applies only through the production entrypoint; local startup
keeps its existing logging. In an SSH terminal, follow the current file across
rotation with:

```sh
tail -n 100 -F /var/opt/audioai/storage/logs/audioai.log
```

Press Ctrl+C to stop following; the API keeps running. Python worker exceptions
include the job ID and traceback. Raw FFmpeg/Demucs subprocess output and the
pre-Uvicorn GPU startup check still go to the container console, not this file.
The log can contain request paths and diagnostic error details; restrict access.
It is ephemeral and can be lost with the instance. Use external logging for
durable history. File logging requires building and deploying the updated image;
it does not appear automatically in an already-running old image.

Open the group's instances and container logs in the SaladCloud portal. Check
startup package/GPU messages and Uvicorn logs. For longer retention, configure a
supported external log destination in the portal. Do not log tokens or audio data.
GitHub Actions logs show image build checks, tests, previous image, and rollout
status. They do not receive full SaladCloud API configuration responses.

These examples use a POSIX shell and an authenticated Gateway. Read secrets from
your environment. On Windows, use `curl.exe` and adapt environment syntax.

```sh
curl --fail-with-body -H "Salad-Api-Key: $SALAD_GATEWAY_API_KEY" "$SALAD_GATEWAY_URL/health"
curl --fail-with-body -H "Salad-Api-Key: $SALAD_GATEWAY_API_KEY" "$SALAD_GATEWAY_URL/"
curl --fail-with-body -H "Salad-Api-Key: $SALAD_GATEWAY_API_KEY" \
  -F 'file=@sample.wav' "$SALAD_GATEWAY_URL/api/v1/audio/separate"
curl --fail-with-body -H "Salad-Api-Key: $SALAD_GATEWAY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://www.youtube.com/watch?v=BaW_jenozKc"}' \
  "$SALAD_GATEWAY_URL/api/v1/audio/separate-youtube"
```

The POST returns 202 and a `jobId`. Poll `/api/v1/jobs/<jobId>`, then request
`/api/v1/jobs/<jobId>/result` and download `/api/v1/jobs/<jobId>/files/vocals`
(also drums, bass, guitar and other). Send the Gateway header on each request.
Check that generated file URLs use the public HTTPS origin. If proxy headers need
adjustment, configure trusted proxy handling for your actual Gateway; do not
blindly trust forwarded headers from every client. Use the known Gateway base URL
and returned relative endpoint paths when testing.

## Updates, validation and rollback

After enabling deployment, a code push to `main` publishes the image and runs
`deploy/salad_deploy.py`. It only sends PATCH to the configured existing group:

```json
{"container":{"image":"ghcr.io/<owner>/babs-audio-ai:<sha>"}}
```

For private images, it also sends `container.registry_authentication.basic` with
the username/password from secrets. No CPU, RAM, GPU class, replicas, environment,
Gateway, probes or other settings are sent in the patch. The script checks that
other returned configuration stays the same. It refuses a group with pending
changes or a replica count other than one. Do not edit the group concurrently.

Validation polls GET group and GET instances for up to 30 minutes. It requires the
requested image, no pending change, exactly one ready instance with the group's
current version, and a successful Gateway `/health`. This prevents accepting an
old instance's healthy response as proof of the new rollout. It is still a health
check, not an end-to-end audio quality or GPU memory test. An unavailable node or
slow image pull can exceed the timeout. Inspect the portal before retrying.

The previous image is recorded in the deployment log and GitHub job summary
**before** PATCH. A timeout or failed validation fails the job and prints rollback
guidance. It does not automatically replace an image that an operator may already
be repairing. Cancellation can leave an update in progress; always inspect it.

Manual rollback:

1. Set `ENABLE_SALAD_DEPLOY=false` and ensure no deployment job is running.
2. Find the previous full SHA image in the last deployment summary. Confirm its
   GHCR package version still exists; retain working SHA versions for this reason.
3. Wait for any pending platform change to finish. In the SaladCloud portal, edit
   only the image to that previous SHA and re-enter private registry login if asked.
   Preserve the hardware, Gateway, environment, probes and replica settings.
4. Wait for the previous image to become ready and repeat REST/audio tests.
5. Fix or revert source separately before enabling automatic deployment again.

For an API-based rollback to a previous SHA, the same script can be run from a
trusted local shell with the listed environment variables and `DEPLOY_IMAGE` set
to that SHA image. This is a real deployment action. The script itself does not
check `ENABLE_SALAD_DEPLOY`; that switch gates the GitHub Actions job. Do not run
the script as a syntax check. No deployment has been performed by this change.

## Reallocation, storage and application limits

If a provider goes offline, SaladCloud can allocate another matching machine and
pull the complete image. Its entrypoint runs automatically. No SSH, Python/CUDA
installation or manual Uvicorn command is needed. This depends on GPU availability,
valid registry credentials and image retention. Pulling a large CUDA image takes
time and is not instant failover.

Treat writable container storage as **ephemeral**. Uploads, processing files and
results can disappear on replacement/reallocation. In-memory job records always
disappear on restart, even if files survive. Clients must treat interrupted jobs
as lost and retry with their original input. Monitor disk use: the existing app
does not implement retention for all uploads/results or limit the pending queue.
The 100 MB input limit does not limit expanded WAV/stem disk usage; 15-minute
tracks can consume several GB while processing. Allow sufficient scratch disk.

For durable storage, plan an explicit application change using S3 or Cloudflare
R2 for original uploads and results, plus an external job database and durable
queue. Use scoped credentials, encryption, retention/lifecycle rules and signed
download URLs. S3/R2 is not a drop-in writable `STORAGE_PATH` filesystem and adding
environment variables alone will not make this implementation persistent. That
integration is outside this deployment change. Back up files externally before
reallocation if they must be kept, but this alone cannot restore in-memory jobs.

## Production security and free quota

The existing API has no application authentication, ownership checks, rate limit,
or queue bound. CORS currently allows only the two local frontend origins; it is
not access control. Keep Gateway authentication enabled and put an authenticated
backend/proxy in front for browser clients. Never put a SaladCloud account API key
in browser JavaScript. Add request/connection limits and abuse controls at that
edge; protect upload and result endpoints. Do not expose this API anonymously to
the internet. A production frontend may also need a separately reviewed CORS
change. Process only content you have permission to use.

yt-dlp can fail because of YouTube changes, authentication challenges, IP limits
or blocked provider networks. Node.js availability does not guarantee every video
will download. The pinned yt-dlp version is preserved; review updates separately.

Only the standard `ubuntu-latest` runner and official free actions are used.
Documentation-only pushes do not start builds. One platform, dependency layers,
GHA cache `mode=min`, and serialized builds reduce work. There is no Docker image
artifact upload and no duplicate CPU/GPU dependency installation on the runner.
Old caches can be evicted: the CUDA image is large and a cold build can take time.
The runner removes unused Android/.NET/GHC toolchains to reclaim disk; no app data
is deleted. If disk still fills, inspect build logs and clean stale Actions caches.

Public repositories have free standard hosted runner use. Private repositories
have a monthly included Actions allowance; inspect your account's current billing
dashboard instead of assuming unlimited minutes. Keep cache within the included
limit, remove unused caches and obsolete package versions, and configure a budget
that stops paid usage. Preserve SHA images needed for rollback. GHCR container
image storage/bandwidth is currently free under GitHub's Container registry policy;
verify policy changes before relying on this indefinitely. SaladCloud GPU use is
separately billed and is not part of GitHub Free.

## Official references

API payload, authentication and instance fields were checked against official
SaladCloud documentation on 2026-12-24:

- [Update Container Group](https://docs.salad.com/reference/saladcloud-api/container-groups/update-container-group)
- [Get Container Group](https://docs.salad.com/reference/saladcloud-api/container-groups/get-container-group)
- [List Container Group Instances](https://docs.salad.com/reference/saladcloud-api/container-groups/list-container-group-instances)
- [Platform overview and IPv6 Gateway](https://docs.salad.com/container-engine/explanation/core-concepts/overview)
- [Health probes](https://docs.salad.com/container-engine/explanation/infrastructure-platform/health-probes)
- [PyTorch previous versions, CUDA 11.8 wheels](https://pytorch.org/get-started/previous-versions/)
- [GitHub Container registry authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
- [GitHub Packages billing and Container registry policy](https://docs.github.com/en/billing/concepts/product-billing/github-packages)

## Validation in the preparation environment

Checked on Windows with the existing Python 3.11 CPU virtual environment:

- 21 unit tests passed: 12 existing application tests and 9 mocked deployment tests.
  Deployment tests make no network requests and do not update SaladCloud.
- Existing environment `pip check`: no broken requirements.
- Existing pinned PyPI releases were available and declare Python 3.11 support.
  Official PyTorch documentation lists the 2.5.1 CUDA 11.8 wheel combination.
- Python AST and workflow YAML parsing passed; Git Bash `bash -n` passed.
- actionlint 1.7.12 passed. Hadolint 2.17.0 reported no errors and one warning:
  Debian system packages are not version-pinned (DL3008). This allows current
  Bookworm updates but means fresh builds can have different system package versions.
- Docker was not installed/available, so no Docker build, Linux dependency install,
  model download, GPU startup or live SaladCloud test was run here. These remain
  required before calling this deployment production-verified.

The existing tests emit a Starlette warning about deprecated httpx TestClient
integration. Tests pass; the application dependencies were left unchanged.
