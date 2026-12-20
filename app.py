import os
import re
import time
import threading
import subprocess
import requests
from flask import Flask, render_template_string, request, jsonify, send_from_directory

app = Flask(__name__)
DOWNLOAD_FOLDER = "recordings"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

state = {
    "status": "idle",
    "message": "جاهز لبدء التسجيل",
    "filename": None,
    "process": None
}

HTML_PAGE = """
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>مسجل البث المباشر السحابي</title>
    <style>
        body { font-family: Tahoma, sans-serif; background: #121212; color: #fff; text-align: center; padding: 20px; }
        .box { max-width: 450px; margin: 40px auto; background: #1e1e1e; padding: 25px; border-radius: 12px; box-shadow: 0 4px 15px rgba(0,0,0,0.5); }
        input { width: 90%; padding: 12px; margin: 15px 0; border-radius: 8px; border: 1px solid #333; background: #2a2a2a; color: #fff; font-size: 16px; }
        button { width: 95%; padding: 12px; margin: 8px 0; border: none; border-radius: 8px; font-size: 16px; font-weight: bold; cursor: pointer; }
        .btn-start { background: #e91e63; color: white; }
        .btn-stop { background: #ff9800; color: black; display: none; }
        .btn-download { background: #4caf50; color: white; text-decoration: none; padding: 12px; border-radius: 8px; display: none; width: 88%; margin-top: 10px; font-weight: bold; }
        #status { margin-top: 15px; font-size: 14px; color: #bbb; }
    </style>
</head>
<body>
    <div class="box">
        <h2>🎥 مسجل البث المباشر</h2>
        <p style="font-size: 13px; color: #aaa;">أدخل رابط البث (تانجو أو m3u8) للتسجيل على السيرفر</p>
        <input type="text" id="urlInput" placeholder="https://tango.me... أو رابط m3u8">
        <button class="btn-start" id="startBtn" onclick="startRec()">🔴 بدء التسجيل</button>
        <button class="btn-stop" id="stopBtn" onclick="stopRec()">⏹ إيقاف وحفظ الفيديو</button>
        <div id="status">الحالة: في انتظار الرابط...</div>
        <a id="downloadLink" class="btn-download" download>⬇️ تحميل الفيديو (MP4)</a>
    </div>

    <script>
        function startRec() {
            const url = document.getElementById('urlInput').value.trim();
            if (!url) return alert("يرجى إدخال الرابط أولاً");
            fetch('/start', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({url: url})
            }).then(r => r.json()).then(data => {
                document.getElementById('status').innerText = data.message;
                if (data.ok) {
                    document.getElementById('startBtn').style.display = 'none';
                    document.getElementById('stopBtn').style.display = 'inline-block';
                    document.getElementById('downloadLink').style.display = 'none';
                }
            });
        }

        function stopRec() {
            fetch('/stop', {method: 'POST'}).then(r => r.json()).then(data => {
                document.getElementById('status').innerText = data.message;
            });
        }

        setInterval(() => {
            fetch('/status').then(r => r.json()).then(data => {
                document.getElementById('status').innerText = "الحالة: " + data.message;
                if (data.status === 'recording') {
                    document.getElementById('startBtn').style.display = 'none';
                    document.getElementById('stopBtn').style.display = 'inline-block';
                } else {
                    document.getElementById('startBtn').style.display = 'inline-block';
                    document.getElementById('stopBtn').style.display = 'none';
                }
                if (data.status === 'finished' && data.filename) {
                    const dl = document.getElementById('downloadLink');
                    dl.href = '/download/' + data.filename;
                    dl.style.display = 'inline-block';
                }
            });
        }, 3000);
    </script>
</body>
</html>
"""

def extract_m3u8(url_or_user):
    if url_or_user.endswith(".m3u8"):
        return url_or_user
    match = re.search(r"tango\.me/(?:live/)?([a-zA-Z0-9_.-]+)", url_or_user)
    username = match.group(1) if match else url_or_user.strip("@/")
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(f"https://tango.me{username}", headers=headers, timeout=10)
        m3u8_match = re.search(r'(https?://[^\s"\']+\.m3u8[^\s"\']*)', res.text)
        if m3u8_match:
            return m3u8_match.group(1)
    except Exception:
        pass
    return url_or_user if url_or_user.startswith("http") else None

def record_task(stream_url):
    filename = f"stream_{int(time.time())}.mp4"
    filepath = os.path.join(DOWNLOAD_FOLDER, filename)
    cmd = ["ffmpeg", "-y", "-i", stream_url, "-c", "copy", "-bsf:a", "aac_adtstoasc", filepath]
    
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    state["process"] = proc
    state["status"] = "recording"
    state["message"] = "🔴 جاري تسجيل البث المباشر على السيرفر..."
    
    proc.wait()
    state["process"] = None
    
    if os.path.exists(filepath) and os.path.getsize(filepath) > 10000:
        state["status"] = "finished"
        state["filename"] = filename
        state["message"] = "✅ اكتمل التسجيل! اضغط على زر التحميل بالأسفل."
    else:
        state["status"] = "error"
        state["message"] = "❌ فشل التسجيل أو البث غير متاح حالياً."

@app.route("/")
def index():
    return render_template_string(HTML_PAGE)

@app.route("/start", methods=["POST"])
def start():
    if state["status"] == "recording":
        return jsonify({"ok": False, "message": "يوجد تسجيل نشط بالفعل!"})
    
    url = request.json.get("url", "").strip()
    stream_url = extract_m3u8(url)
    if not stream_url:
        return jsonify({"ok": False, "message": "❌ لم يتم العثور على رابط بث صالح."})
    
    for f in os.listdir(DOWNLOAD_FOLDER):
        os.remove(os.path.join(DOWNLOAD_FOLDER, f))
        
    state["filename"] = None
    threading.Thread(target=record_task, args=(stream_url,), daemon=True).start()
    return jsonify({"ok": True, "message": "⏳ جاري الاتصال بالبث..."})

@app.route("/stop", methods=["POST"])
def stop():
    proc = state.get("process")
    if proc:
        try:
            proc.communicate(input=b'q', timeout=5)
        except Exception:
            proc.terminate()
        return jsonify({"message": "⏳ جاري حفظ وإنهاء الفيديو..."})
    return jsonify({"message": "لا يوجد تسجيل نشط."})

@app.route("/status")
def get_status():
    return jsonify({
        "status": state["status"],
        "message": state["message"],
        "filename": state["filename"]
    })

@app.route("/download/<filename>")
def download(filename):
    return send_from_directory(DOWNLOAD_FOLDER, filename, as_attachment=True)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
