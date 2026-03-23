"""
ytdl-server — Server tải video/audio nhẹ cho cloud deploy
Routes:
  GET  /ping       — health check
  POST /download   — tải video/audio, trả file stream về browser
"""

from flask import Flask, request, jsonify, Response, stream_with_context
import os, tempfile, re, time, shutil, threading

app = Flask(__name__)

# ── CORS ──────────────────────────────────────────────────────────────────────
@app.after_request
def _cors(r):
    r.headers['Access-Control-Allow-Origin']  = '*'
    r.headers['Access-Control-Allow-Methods'] = 'GET,POST,OPTIONS'
    r.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
    r.headers['Access-Control-Max-Age']       = '86400'
    return r

@app.route('/', defaults={'_p': ''}, methods=['OPTIONS'])
@app.route('/<path:_p>',             methods=['OPTIONS'])
def _options(_p): return '', 204

# ── Config ────────────────────────────────────────────────────────────────────
ALLOWED = ['youtube.com','youtu.be','tiktok.com','facebook.com',
           'fb.watch','instagram.com','twitter.com','x.com']

_RES_MAP = {
    'video_4k':2160,'video_2k':1440,'video_1080':1080,
    'video_720':720,'video_480':480,'video_360':360,
    'video_240':240,'video_144':144,
}

def sanitize(name):
    return re.sub(r'[\\/*?:"<>|]','',name).strip()[:80] or 'video'

def validate(url):
    return any(d in url for d in ALLOWED)

def build_opts(fmt, out_tmpl):
    base = {
        'outtmpl'                      : out_tmpl,
        'noplaylist'                   : True,
        'quiet'                        : True,
        'no_warnings'                  : True,
        'socket_timeout'               : 60,
        'retries'                      : 3,
        'concurrent_fragment_downloads': 4,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/124.0.0.0 Safari/537.36'
            )
        },
    }
    f = fmt.lower().strip()
    q = '128'
    if '_' in f and f.startswith('mp3'):
        q = f.split('_')[1]
        f = 'mp3'

    if f == 'mp3':
        base['format'] = 'bestaudio[ext=m4a]/bestaudio[ext=opus]/bestaudio/best'
        base['postprocessors'] = [{
            'key'             : 'FFmpegExtractAudio',
            'preferredcodec'  : 'mp3',
            'preferredquality': q,
        }]
        return base, 'mp3'

    max_h = _RES_MAP.get(f, 720)
    base['format'] = (
        f'bestvideo[height<={max_h}][ext=mp4]+bestaudio[ext=m4a]'
        f'/bestvideo[height<={max_h}]+bestaudio'
        f'/best[height<={max_h}]/best'
    )
    base['merge_output_format'] = 'mp4'
    return base, 'mp4'

# ── Cleanup thread ────────────────────────────────────────────────────────────
def cleanup(path, delay=60):
    """Xóa file tạm sau delay giây"""
    def _rm():
        time.sleep(delay)
        try: shutil.rmtree(path, ignore_errors=True)
        except: pass
    threading.Thread(target=_rm, daemon=True).start()

# ── Routes ────────────────────────────────────────────────────────────────────
@app.route('/ping')
def ping():
    return jsonify({'status': 'ok', 'service': 'ytdl-server'})

@app.route('/download', methods=['POST'])
def download():
    import yt_dlp

    data    = request.get_json() or {}
    url     = data.get('url','').strip()
    fmt     = data.get('format','mp3')
    mp3q    = data.get('mp3_quality','128')

    # Ghép mp3 + quality
    if fmt == 'mp3':
        fmt = 'mp3_' + mp3q

    if not url:
        return jsonify({'error':'Thiếu URL'}), 400
    if not validate(url):
        return jsonify({'error':'URL không hỗ trợ'}), 400

    work_dir = tempfile.mkdtemp()
    out_tmpl = os.path.join(work_dir, '%(title)s.%(ext)s')
    opts, ext = build_opts(fmt, out_tmpl)

    t0 = time.time()
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as e:
        shutil.rmtree(work_dir, ignore_errors=True)
        err = str(e)
        if 'rate-limit' in err.lower():
            return jsonify({'error':'YouTube rate-limit — thử lại sau 1-2 phút'}), 429
        return jsonify({'error': err[:300]}), 500

    # Tìm file
    files = sorted(
        [f for f in os.listdir(work_dir) if os.path.isfile(os.path.join(work_dir,f))],
        key=lambda x: os.path.getmtime(os.path.join(work_dir,x)), reverse=True
    )
    if not files:
        shutil.rmtree(work_dir, ignore_errors=True)
        return jsonify({'error':'Không tìm thấy file sau khi tải'}), 500

    filepath = os.path.join(work_dir, files[0])
    filename = files[0]
    size_mb  = round(os.path.getsize(filepath)/1024/1024, 1)
    elapsed  = round(time.time()-t0, 1)

    mime = 'audio/mpeg' if filename.endswith('.mp3') else 'video/mp4'

    print(f'[DL] ✅ {filename} ({size_mb}MB, {elapsed}s)')

    # Stream file về browser rồi xóa
    def generate():
        with open(filepath, 'rb') as f:
            while True:
                chunk = f.read(1024*64)
                if not chunk: break
                yield chunk
        cleanup(work_dir)

    return Response(
        stream_with_context(generate()),
        mimetype=mime,
        headers={
            'Content-Disposition': f'attachment; filename="{filename}"',
            'Content-Length'     : str(os.path.getsize(filepath)),
            'X-Filename'         : filename,
            'X-Size-MB'          : str(size_mb),
            'X-Elapsed-S'        : str(elapsed),
        }
    )

# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5002))
    print(f'[ytdl-server] Running on port {port}')
    app.run(host='0.0.0.0', port=port, debug=False, threaded=True)
