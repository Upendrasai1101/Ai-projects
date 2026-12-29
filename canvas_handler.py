"""Temporary, owner-scoped canvas storage for local sessions."""
import base64
import binascii
import io
import re
import threading
from collections import OrderedDict
from flask import Blueprint, request, jsonify
from PIL import Image, UnidentifiedImageError
from accounts import actor_id

canvas_bp = Blueprint('canvas', __name__)
_canvas_store = OrderedDict()
_lock = threading.RLock()
_MAX_BYTES = 2 * 1024 * 1024
_MAX_ITEMS = 16


def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[\w-]{1,128}', value):
        return None
    return (actor_id(), value)


@canvas_bp.post('/save')
def save_canvas():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error='Invalid canvas request.'), 400
    key = _key(body.get('session_id', 'default'))
    value = body.get('image', '')
    if not key or not isinstance(value, str):
        return jsonify(error='Invalid canvas request.'), 400
    prefix = 'data:image/png;base64,'
    if value.startswith(prefix):
        value = value[len(prefix):]
    if not value or len(value) > 4 * ((_MAX_BYTES + 2) // 3):
        return jsonify(error='Canvas image is empty or too large.'), 400
    try:
        decoded = base64.b64decode(value, validate=True)
        if len(decoded) > _MAX_BYTES:
            return jsonify(error='Canvas image is too large.'), 400
        with Image.open(io.BytesIO(decoded)) as img:
            if img.format != 'PNG' or img.width * img.height > 4_000_000:
                return jsonify(error='Invalid or oversized PNG.'), 400
            img.verify()
    except (ValueError, binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        return jsonify(error='Invalid PNG image.'), 400
    with _lock:
        _canvas_store[key] = value
        _canvas_store.move_to_end(key)
        while len(_canvas_store) > _MAX_ITEMS:
            _canvas_store.popitem(last=False)
    return jsonify(status='saved', message='Canvas received.', size_kb=len(decoded)//1024)


@canvas_bp.get('/load')
def load_canvas():
    key = _key(request.args.get('session_id', 'default'))
    if not key:
        return jsonify(error='Invalid canvas request.'), 400
    with _lock:
        value = _canvas_store.get(key)
    return jsonify(image=f'data:image/png;base64,{value}' if value else None)
