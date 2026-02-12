from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), unique=True)
    session = db.Column(db.Text)          # StringSession.save()
    proxy = db.Column(db.String(200))     # например socks5://user:pass@ip:port

class Campaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    message = db.Column(db.Text)
    contacts_file = db.Column(db.String(200))  # путь к файлу CSV
    progress = db.Column(db.Integer, default=0)
    total = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default='pending')  # pending, running, done, error
    stats = db.Column(db.Text)  # json {'sent':0, 'errors':0, ...}
    accounts = db.relationship('Account', secondary='campaign_accounts', backref='campaigns')

campaign_accounts = db.Table('campaign_accounts',
    db.Column('campaign_id', db.Integer, db.ForeignKey('campaign.id')),
    db.Column('account_id', db.Integer, db.ForeignKey('account.id'))
)

class Contact(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100))
    source_chat = db.Column(db.String(100))