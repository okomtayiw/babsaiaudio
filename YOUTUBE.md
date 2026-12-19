# Audio dari YouTube

Di PowerShell pada D:\AudioAI, pasang dependensi tambahan:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-youtube.txt
```

FFmpeg dan Node.js harus tersedia pada PATH server. yt-dlp memakai Node.js
sebagai runtime JavaScript. Setelah pemasangan, buka ulang terminal jika perlu.

Hentikan server lama dengan Ctrl+C, lalu jalankan:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Buka http://192.168.100.8:8000/docs dari jaringan lokal. Pilih
POST /api/v1/audio/separate-youtube, klik Try it out, lalu isi:

```json
{"url": "https://www.youtube.com/watch?v=ID_VIDEO_11"}
```

Ganti URL contoh dengan URL video sebenarnya. Klik Execute, salin jobId,
lalu cek GET /api/v1/jobs/{job_id}. Tahap DOWNLOADING dilanjutkan dengan
PREPROCESSING, SEPARATING, dan FINALIZING. Setelah COMPLETED, buka
GET /api/v1/jobs/{job_id}/result untuk memperoleh lima track hasil.

URL watch, youtu.be, shorts, embed, dan live dengan ID video valid diterima.
Parameter tambahan dihapus; URL video yang menyertakan playlist hanya
memproses satu video. URL playlist saja ditolak (422). Siaran langsung,
video yang akan tayang, dan video tanpa durasi diketahui tidak diproses.

Pengaturan opsional di .env (tidak perlu ditambahkan bila memakai default):

```dotenv
YOUTUBE_MAX_DURATION_SECONDS=900
YOUTUBE_MAX_DOWNLOAD_SIZE_MB=100
YOUTUBE_DOWNLOAD_TIMEOUT_SECONDS=300
```

Durasi maksimal bawaan 15 menit; timeout unduh 5 menit. Batas ukuran
diberikan ke yt-dlp dan diperiksa ulang setelah unduhan. Jika server sumber
tidak memberikan ukuran, unduhan sementara dapat melebihi batas sebelum
ditolak. File unduhan parsial dibersihkan jika proses gagal.

Jika status FAILED, periksa error pada endpoint status dan log terminal.
Video privat, terbatas wilayah, atau yang meminta login mungkin tidak dapat
diambil. Gunakan video yang Anda berhak unduh dan proses. Metadata status
tetap tersimpan di RAM dan hilang saat restart, seperti unggahan biasa.

Dokumentasi yt-dlp: https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp

Pengujian otomatis (unduhan dan Demucs disimulasikan):

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
