# FILE: modules/pad/pad_routes.py

from flask import Blueprint, request, jsonify
from accounts import account, store
from user_profile import get_user_id       # V8.3 session UID — already exists
import os
import tempfile

pad_bp  = Blueprint("pad", __name__)
PAD_DIR = "user_pads"
os.makedirs(PAD_DIR, exist_ok=True)   # auto-creates folder on first import


def _pad_path() -> str:
    """Returns this user's pad file path, scoped by session UID."""
    return os.path.join(PAD_DIR, f"{get_user_id()}.txt")


@pad_bp.route("/load", methods=["GET"])
def load_pad():
    """
    GET /pad/load
    Returns this user's saved notes as a string.
    Returns empty string if user has no saved notes yet.

    Response: { "notes": "<text>" }
    """
    try:
        if account() and store() and getattr(store(),'turso',False):
            row=store().one('SELECT notes FROM pad_notes WHERE account_id=?',(account()['id'],))
            return jsonify(notes=row['notes'] if row else '')
        path = _pad_path()
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return jsonify({"notes": f.read()})
        return jsonify({"notes": ""})
    except Exception as e:
        return jsonify({"error": "Notepad unavailable. Please try again."}), 500


@pad_bp.route("/save", methods=["POST"])
def save_pad():
    """
    POST /pad/save
    Overwrites this user's saved notes with the new content.
    Called by the frontend after a debounce delay (1.5s after last keystroke).

    Request body: { "notes": "<text>" }
    Response:     { "status": "saved" }
    """
    try:
        body = request.get_json(silent=True)
        notes = body.get("notes") if isinstance(body,dict) else None
        if not isinstance(notes,str) or len(notes)>100000:
            return jsonify(error="Invalid or oversized note."),400
        if account() and store() and getattr(store(),'turso',False):
            store().write('INSERT INTO pad_notes(account_id,notes) VALUES(?,?) ON CONFLICT(account_id) DO UPDATE SET notes=excluded.notes',(account()['id'],notes))
            return jsonify(status='saved')
        path=_pad_path()
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=PAD_DIR,delete=False) as f:
                tmp=f.name
                f.write(notes)
            os.replace(tmp,path)
            tmp=None
        finally:
            if tmp and os.path.exists(tmp): os.unlink(tmp)
        return jsonify({"status": "saved"})
    except Exception as e:
        return jsonify({"error": "Notepad unavailable. Please try again."}), 500
