import os
import json
from flask import Flask, render_template, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from telethon.sessions import StringSession
from telethon.sync import TelegramClient
from telethon.errors import SessionPasswordNeededError
from werkzeug.utils import secure_filename
from models import db, Account, Campaign, Contact
from tasks import celery, send_campaign, parse_contacts

load_dotenv()

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['API_ID'] = int(os.getenv('API_ID'))
app.config['API_HASH'] = os.getenv('API_HASH')
app.config['CELERY_BROKER_URL'] = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
app.config['CELERY_RESULT_BACKEND'] = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
app.config['UPLOAD_FOLDER'] = 'bases'
app.config['ALLOWED_EXTENSIONS'] = {'csv', 'txt'}

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db.init_app(app)

# Важно: конфиг для Celery должен быть после создания celery в tasks.py
celery.conf.update(app.config)

with app.app_context():
    db.create_all()

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']

@app.route('/')
def index():
    accounts = Account.query.all()
    campaigns = Campaign.query.all()
    return render_template('index.html', accounts=accounts, campaigns=campaigns)

@app.route('/add_account', methods=['POST'])
def add_account():
    phone = request.form.get('phone')
    proxy = request.form.get('proxy') or None

    if not phone:
        return jsonify({'error': 'Номер телефона обязателен'}), 400

    try:
        client = TelegramClient(StringSession(), app.config['API_ID'], app.config['API_HASH'])
        client.connect()

        if not client.is_user_authorized():
            client.send_code_request(phone)
            code = input(f"Введите код из Telegram для {phone}: ")
            try:
                client.sign_in(phone, code)
            except SessionPasswordNeededError:
                password = input("Введите 2FA-пароль: ")
                client.sign_in(password=password)

        session_str = client.session.save()
        account = Account(phone=phone, session=session_str, proxy=proxy)
        db.session.add(account)
        db.session.commit()
        client.disconnect()

        return jsonify({'status': 'Аккаунт добавлен успешно'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/create_campaign', methods=['POST'])
def create_campaign():
    name = request.form.get('name')
    message = request.form.get('message')
    accounts_ids = request.form.getlist('accounts')

    if 'contacts' not in request.files or not request.files['contacts'].filename:
        return jsonify({'error': 'Загрузите файл с контактами'}), 400

    file = request.files['contacts']
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(path)
    else:
        return jsonify({'error': 'Неверный формат файла (только .csv / .txt)'}), 400

    campaign = Campaign(
        name=name,
        message=message,
        contacts_file=path
    )

    for acc_id in accounts_ids:
        acc = Account.query.get(acc_id)
        if acc:
            campaign.accounts.append(acc)

    db.session.add(campaign)
    db.session.commit()

    send_campaign.delay(campaign.id)

    return jsonify({'status': 'Рассылка создана и запущена в фоне'})

@app.route('/parse_contacts', methods=['POST'])
def start_parse():
    chat = request.form.get('chat')
    account_id = request.form.get('account_id')

    if not chat or not account_id:
        return jsonify({'error': 'Укажите чат и аккаунт'}), 400

    parse_contacts.delay(chat, int(account_id))
    return jsonify({'status': 'Парсинг запущен в фоне'})

@app.route('/stats/<int:campaign_id>')
def get_stats(campaign_id):
    campaign = Campaign.query.get(campaign_id)
    if not campaign:
        return jsonify({'error': 'Рассылка не найдена'}), 404
    stats = json.loads(campaign.stats or '{}')
    return jsonify({
        'name': campaign.name,
        'status': campaign.status,
        'progress': f"{campaign.progress}/{campaign.total}",
        'stats': stats
    })

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
