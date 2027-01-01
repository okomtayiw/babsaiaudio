# AudioAI

AudioAI is a FastAPI backend that uses Demucs to separate audio into five tracks:
vocals, drums, bass, guitar, and other instruments (including piano).
You can upload a file or use a YouTube URL.
The five downloads are 320 kbps MP3 files (`audio/mpeg`). Demucs uses WAV
internally. Final export requires FFmpeg with the libmp3lame encoder.

## Run the existing project

Open the project folder in VS Code. Run these commands in the PowerShell terminal:

```powershell
cd D:\AudioAI
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8888
```

Open http://127.0.0.1:8888/docs to try the API.
Open http://127.0.0.1:8888/health to check the server.

Press Ctrl+C to stop the server. If a job is still running, the server waits for it to finish.

## Set up the project after cloning

You need Git, Python 3.11, and FFmpeg. The YouTube feature also needs Node.js.
Make sure FFmpeg and Node.js are available on your PATH.

Replace the values in angle brackets with your repository URL and folder name:

```powershell
git clone <YOUR_REPOSITORY_URL>
cd <CLONED_PROJECT_FOLDER>
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install torch==2.5.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cpu
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8888
```

Run these commands from the main project folder so the app can find `.env` and its data folders.

The versions in `requirements.txt` come from the current local environment.
A fresh installation on another computer has not been tested yet.
The model files are not stored in Git. Demucs may need an internet connection
to download them the first time you process audio.

## Use the API

1. Open `/docs`. Choose `POST /api/v1/audio/separate` to upload a file.
2. For YouTube, choose `POST /api/v1/audio/separate-youtube` and send a JSON body with a `url` field.
3. Copy the `jobId`. Check `GET /api/v1/jobs/{job_id}` to see the job status.
4. When the status is `COMPLETED`, use `GET /api/v1/jobs/{job_id}/result` to get the file links.

Output files are saved in `storage/results/{jobId}/` unless you change `STORAGE_PATH`.
Job status is stored in memory. It is lost when the server restarts, but the output files stay on disk.
Use one Uvicorn process because job status is not shared between processes.

For YouTube instructions and download limits, see [YOUTUBE.md](YOUTUBE.md) (in Indonesian).

## Access the app on your local network

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8888
```

If the server IP is `192.168.100.8`, open http://192.168.100.8:8888/docs
from another device on the same network.

If Windows Firewall blocks the connection, run this command in PowerShell as Administrator:

```powershell
New-NetFirewallRule -DisplayName "AudioAI TCP 8888 LAN" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8888 -RemoteAddress LocalSubnet
```

`APP_HOST` and `APP_PORT` in `.env` do not set the Uvicorn command options automatically.
Use `--host` and `--port` as shown above.

## Project structure

```text
app/main.py                 FastAPI entry point
app/config/                 Settings loaded from .env
app/controllers/            HTTP endpoints
app/models/                 Data models and request validation
app/repositories/           Job status storage in memory
app/services/               Audio processing and YouTube downloads
app/workers/                Background job queue
tests/                      Automated tests
```

## Run tests

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests simulate downloads and audio separation.
They do not download videos or run the full Demucs process.

## Save changes with Git

```powershell
git status
git diff
git add app tests README.md
git diff --cached
git commit -m "Describe your changes"
```

The `.gitignore` file keeps `.env`, virtual environments, Python cache files,
AI models, input files, output audio, PDFs in `output/`, and temporary files out of Git.
The source code in `app/models/` is still tracked.
These rules exclude the main data folders, not every audio file by its extension.

Use `.env.example` as a settings template. Keep your local settings in `.env`.

## Connect to GitHub or GitLab

Create an empty repository on your chosen service. Replace the example URL below with your repository URL:

```powershell
git remote add origin https://github.com/USERNAME/AudioAI.git
git push -u origin main
```

Sign in through Git Credential Manager if asked.
If `origin` is already set, skip `git remote add origin`.
For later changes, create a commit and run `git push`.
