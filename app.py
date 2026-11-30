"""Coach Check-in Assistant — run with:  python app.py   then open http://localhost:5000"""
import csv
import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from coach.core import MODELS, call_model, check, recap_as_text

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs.csv"  # every run's model, cost, tokens, problems (gitignored)

server = Flask(__name__, static_folder=str(ROOT / "coach" / "static"))


def log_run(res, n_problems):
    new = not RUNS.exists()
    with RUNS.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "model", "cost_usd", "tokens", "seconds", "problems"])
        w.writerow([datetime.datetime.now().isoformat(timespec="seconds"),
                    res["model"], res["cost"], res["tokens"], res["seconds"], n_problems])


@server.get("/")
def index():
    return send_from_directory(server.static_folder, "index.html")


@server.get("/sample")
def sample():
    return send_from_directory(ROOT / "samples", "sample_01_synthetic.txt", mimetype="text/plain")


@server.get("/api/models")
def models():
    return jsonify(MODELS)


@server.post("/api/draft")
def draft():
    body = request.get_json(force=True)
    transcript = (body.get("transcript") or "").strip()
    if len(transcript.split()) < 30:
        return jsonify(error="That transcript looks too short. Paste the whole call."), 400
    try:
        res = call_model(transcript, body.get("tier", "cheap"))
        data = check(res["data"], transcript)
    except Exception as e:  # show the real error to the user instead of a blank page
        return jsonify(error=str(e)), 500
    log_run(res, len(data["problems"]))
    return jsonify(data=data, model=res["model"], cost=res["cost"],
                   tokens=res["tokens"], seconds=res["seconds"])


@server.post("/api/final")
def final():
    """Builds the plain-text recap the coach copies. Nothing is ever sent from here."""
    body = request.get_json(force=True)
    return jsonify(text=recap_as_text(body["recap"], body.get("client_name")))


if __name__ == "__main__":
    server.run(debug=True, port=5000)
