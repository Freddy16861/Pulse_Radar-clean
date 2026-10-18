from sqlalchemy import create_engine, event, URL
from sqlalchemy.orm import sessionmaker
from .settings import DATA, source_defaults
from .models import Source, Profile

DATA.mkdir(parents=True, exist_ok=True)
engine = create_engine(URL.create('sqlite', database=str(DATA / 'pulseradar.db')), connect_args={'check_same_thread': False, 'timeout': 15})

@event.listens_for(engine, 'connect')
def configure_sqlite(connection, record):
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA journal_mode=WAL')
    connection.execute('PRAGMA busy_timeout=15000')

Session = sessionmaker(engine, expire_on_commit=False)

def initialize():
    from alembic.config import Config
    from alembic import command
    from .settings import ROOT
    cfg = Config(str(ROOT / 'backend/alembic.ini'))
    cfg.set_main_option('script_location', str(ROOT / 'backend/alembic'))
    cfg.set_main_option('sqlalchemy.url', engine.url.render_as_string(hide_password=False).replace('%', '%%'))
    from alembic.script import ScriptDirectory
    from alembic.migration import MigrationContext
    from sqlalchemy import inspect
    with engine.connect() as connection:
        current=MigrationContext.configure(connection).get_current_revision()
        has_data=inspect(connection).has_table('events')
    if has_data and current!=ScriptDirectory.from_config(cfg).get_current_head():
        from .scheduler import backup_database
        backup_database()
    command.upgrade(cfg, 'head')
    with Session.begin() as session:
        for data in source_defaults():
            if not session.get(Source, data['id']):
                session.add(Source(**data))
        if not session.get(Profile, 'default'):
            session.add(Profile(id='default', name='默认频道（可编辑）', preferences_json={'topics': ['AI', 'Agent', '开源', '科技'], 'tone': '深入浅出、有证据', 'duration_minutes': 6}))
