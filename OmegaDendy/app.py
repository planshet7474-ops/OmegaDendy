from flask import Flask, render_template, request, redirect, session, url_for, abort
from flask_socketio import SocketIO, join_room, emit
import os, json

app = Flask(__name__)
app.secret_key = 'omega_v169_mapping_fix'
socketio = SocketIO(app, cors_allowed_origins="*")

GAMES_DIR, USERS_DIR = 'static/games', 'users'
rooms_db = {} 

def get_user(u):
    p = os.path.join(USERS_DIR, str(u), 'profile.json')
    return json.load(open(p, 'r', encoding='utf-8')) if os.path.exists(p) else None

@app.route('/')
def index():
    games = []
    if os.path.exists(GAMES_DIR):
        for d in os.listdir(GAMES_DIR):
            p = os.path.join(GAMES_DIR, d, 'config.json')
            conf = json.load(open(p)) if os.path.exists(p) else {"max": 2}
            games.append({"name": d, "max": conf.get("max", 2)})
    return render_template('index.html', games=games)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        ud = get_user(u)
        if ud and str(ud['password']) == str(p):
            session['user'], session['admin'] = u, ud.get('is_admin', False)
            return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        u, p = request.form.get('u'), request.form.get('p')
        if u and p and not get_user(u):
            os.makedirs(os.path.join(USERS_DIR, u), exist_ok=True)
            with open(os.path.join(USERS_DIR, u, 'profile.json'), 'w', encoding='utf-8') as f:
                json.dump({"username": u, "password": p, "is_admin": False}, f)
            return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not session.get('admin'): abort(403)
    if request.method == 'POST':
        t = request.form.get('t').strip().replace(" ", "_")
        m = int(request.form.get('m', 2))
        p = os.path.join(GAMES_DIR, t); os.makedirs(p, exist_ok=True)
        if 'rom' in request.files: request.files['rom'].save(os.path.join(p, 'game.nes'))
        if 'cover' in request.files: request.files['cover'].save(os.path.join(p, 'cover.jpg'))
        with open(os.path.join(p, 'config.json'), 'w') as f: json.dump({"max": m}, f)
        return redirect(url_for('index'))
    return render_template('admin.html')

@app.route('/lobby/<game>')
def lobby(game):
    if 'user' not in session: return redirect(url_for('login'))
    p = os.path.join(GAMES_DIR, game, 'config.json')
    conf = json.load(open(p)) if os.path.exists(p) else {"max": 2}
    return render_template('lobby_spa.html', game=game, max_p=conf.get("max", 2))

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('index'))

@socketio.on('join_lobby')
def on_lobby(d):
    join_room(f"lobby_{d['game']}")
    active = [{'id': rid, 'name': r['name'], 'count': len(r['players']), 'max': r['max']} 
              for rid, r in rooms_db.items() if r['game'] == d['game'] and not r.get('priv')]
    emit('update_rooms', {'rooms': active})

@socketio.on('join_room')
def on_join(d):
    rid, game, max_p = d['room'], d['game'], int(d.get('max', 2))
    if rid not in rooms_db:
        rooms_db[rid] = {'players': {}, 'game': game, 'name': rid, 'priv': d.get('priv', False), 'max': max_p}
    join_room(rid)
    p_num = len(rooms_db[rid]['players']) + 1
    rooms_db[rid]['players'][request.sid] = {"name": session.get('user'), "p_num": p_num}
    
    # Ресет у всех при входе нового игрока
    emit('force_reset', room=rid)
    
    emit('init_sync', {'p_num': p_num, 'players': list(rooms_db[rid]['players'].values())}, room=rid)
    
    if p_num > 1:
        first_sid = list(rooms_db[rid]['players'].keys())[0]
        emit('request_state', {'to_sid': request.sid}, room=first_sid)
    
    socketio.emit('update_rooms', room=f"lobby_{game}")

@socketio.on('send_state_to_server')
def on_state(d): emit('apply_state', {'state': d['state']}, room=d['to_sid'])

@socketio.on('key_event')
def on_key(d): emit('remote_key', d, room=d['room'], include_self=False)

@socketio.on('send_lobby_msg')
def on_l(d): emit('new_lobby_msg', {'u': session.get('user'), 'm': d['m']}, room=f"lobby_{d['game']}")

@socketio.on('send_room_msg')
def on_r(d): emit('new_room_msg', {'u': session.get('user'), 'm': d['m']}, room=d['room'])

@socketio.on('disconnect')
def on_disconnect():
    for rid, r in list(rooms_db.items()):
        if request.sid in r['players']:
            g = r['game']
            del r['players'][request.sid]
            if not r['players']: del rooms_db[rid]
            else: emit('init_sync', {'players': list(r['players'].values())}, room=rid)
            socketio.emit('update_rooms', room=f"lobby_{g}")
            break

if __name__ == '__main__':
    socketio.run(app, host='0.0.0.0', port=8000)