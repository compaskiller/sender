import json
import time
from celery import Celery
from telethon.sync import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError
import socks

# Только создание экземпляра Celery, без импорта app/db здесь
celery = Celery('tasks')

@celery.task
def send_campaign(campaign_id):
    from app import app, db
    from models import Account, Campaign, Contact

    with app.app_context():
        campaign = Campaign.query.get(campaign_id)
        if not campaign:
            return

        campaign.status = 'running'
        db.session.commit()

        accounts = campaign.accounts
        if not accounts:
            campaign.status = 'error'
            campaign.stats = json.dumps({'error': 'Нет аккаунтов'})
            db.session.commit()
            return

        try:
            with open(campaign.contacts_file, 'r', encoding='utf-8') as f:
                contacts = [line.strip() for line in f if line.strip()]
        except Exception as e:
            campaign.status = 'error'
            campaign.stats = json.dumps({'error': str(e)})
            db.session.commit()
            return

        campaign.total = len(contacts)
        stats = {'sent': 0, 'errors': 0, 'flood_wait': 0}
        db.session.commit()

        acc_idx = 0
        for contact in contacts:
            account = accounts[acc_idx % len(accounts)]
            acc_idx += 1

            session = StringSession(account.session)
            proxy = None
            if account.proxy:
                p = account.proxy.replace('socks5://', '').split('@')
                if len(p) == 2:
                    auth, host_port = p
                    user, passw = auth.split(':') if ':' in auth else (None, None)
                    host, port = host_port.split(':')
                else:
                    host, port = p[0].split(':')
                    user = passw = None
                proxy = (socks.SOCKS5, host, int(port), True, user, passw)

            client = TelegramClient(session, app.config['API_ID'], app.config['API_HASH'],
                                    proxy=proxy, connection_retries=None)

            try:
                client.start()
                client.send_message(contact, campaign.message)
                stats['sent'] += 1
            except FloodWaitError as e:
                stats['flood_wait'] += 1
                stats['errors'] += 1
                time.sleep(min(e.seconds, 300))
            except Exception as e:
                stats['errors'] += 1
            finally:
                client.disconnect()

            campaign.progress += 1
            campaign.stats = json.dumps(stats)
            db.session.commit()

            time.sleep(4 + acc_idx % 3)

        campaign.status = 'done' if stats['errors'] == 0 else 'error'
        db.session.commit()


@celery.task
def parse_contacts(chat, account_id):
    from app import app, db
    from models import Account, Contact

    with app.app_context():
        account = Account.query.get(account_id)
        if not account:
            return

        session = StringSession(account.session)
        proxy = None
        if account.proxy:
            p = account.proxy.replace('socks5://', '').split('@')
            if len(p) == 2:
                auth, host_port = p
                user, passw = auth.split(':') if ':' in auth else (None, None)
                host, port = host_port.split(':')
            else:
                host, port = p[0].split(':')
                user = passw = None
            proxy = (socks.SOCKS5, host, int(port), True, user, passw)

        client = TelegramClient(session, app.config['API_ID'], app.config['API_HASH'], proxy=proxy)
        client.connect()

        try:
            participants = client.get_participants(chat, aggressive=True)
            added = 0
            for p in participants:
                if hasattr(p, 'username') and p.username:
                    existing = Contact.query.filter_by(username=p.username).first()
                    if not existing:
                        contact = Contact(username=p.username, source_chat=chat)
                        db.session.add(contact)
                        added += 1
            db.session.commit()
            print(f"Добавлено {added} новых контактов из {chat}")
        except Exception as e:
            print(f"Ошибка парсинга: {e}")
        finally:
            client.disconnect()
