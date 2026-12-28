import os
from pathlib import Path

try:
    import psycopg
except ImportError:
    psycopg = None


def connect():
    user = os.getenv("PGUSER", "postgres")
    settings = dict(
        host=os.getenv("PGHOST", "localhost"),
        port=os.getenv("PGPORT", "5432"),
        user=user,
        connect_timeout=5,
    )
    local_file = Path(__file__).resolve().with_name("pgpass.conf")
    if local_file.is_file() and not os.getenv("PGPASSFILE"):
        settings["passfile"] = str(local_file)
    return open_database(settings)


def open_database(settings):
    try:
        return psycopg.connect(dbname="database", **settings)
    except psycopg.OperationalError as error:
        with psycopg.connect(dbname="postgres", autocommit=True, **settings) as admin:
            if admin.execute("SELECT 1 FROM pg_database WHERE datname = 'database'").fetchone():
                raise error
            admin.execute('CREATE DATABASE "database"')
        return psycopg.connect(dbname="database", **settings)


def setup(db, heroes, awards):
    if db.execute("SELECT to_regclass('characters')").fetchone()[0] is None:
        db.execute("ALTER TABLE IF EXISTS d21_characters RENAME TO characters")
    db.execute("""
        CREATE TABLE IF NOT EXISTS heroes (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name text UNIQUE NOT NULL, description text NOT NULL
        );
        CREATE TABLE IF NOT EXISTS characters (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            hero_id integer NOT NULL REFERENCES heroes(id),
            hp integer NOT NULL CHECK (hp >= 1),
            mana integer NOT NULL CHECK (mana >= 0),
            luck integer NOT NULL CHECK (luck >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (hp + mana + luck = 10)
        );
        CREATE TABLE IF NOT EXISTS saves (
            character_id integer PRIMARY KEY REFERENCES characters(id),
            step integer NOT NULL DEFAULT 0 CHECK (step BETWEEN 0 AND 10),
            location text NOT NULL DEFAULT 'Площадь',
            health integer NOT NULL, energy integer NOT NULL,
            clues integer NOT NULL DEFAULT 0,
            finished boolean NOT NULL DEFAULT false,
            saved_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS items (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name text UNIQUE NOT NULL, description text NOT NULL,
            kind text NOT NULL, effect integer NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inventory (
            character_id integer REFERENCES characters(id),
            item_id integer REFERENCES items(id),
            quantity integer NOT NULL DEFAULT 1 CHECK (quantity >= 0),
            PRIMARY KEY (character_id, item_id)
        );
        CREATE TABLE IF NOT EXISTS achievements (
            id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name text UNIQUE NOT NULL, description text NOT NULL
        );
        CREATE TABLE IF NOT EXISTS character_achievements (
            character_id integer REFERENCES characters(id),
            achievement_id integer REFERENCES achievements(id),
            received_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (character_id, achievement_id)
        )
    """)
    for table, entries in [('heroes', heroes), ('achievements', awards)]:
        for name, description in entries.items():
            db.execute(f"""INSERT INTO {table} (name, description) VALUES (%s,%s)
                ON CONFLICT (name) DO UPDATE SET description=excluded.description""",
                (name, description))
    db.execute("""INSERT INTO items (name, description, kind, effect) VALUES
        ('Пирожок', 'Восстанавливает до 2 HP', 'health', 2),
        ('Морс', 'Восстанавливает до 2 маны', 'energy', 2)
        ON CONFLICT (name) DO NOTHING""")
    if db.execute("""SELECT 1 FROM information_schema.columns
        WHERE table_schema=current_schema() AND table_name='characters'
        AND column_name='name'""").fetchone():
        db.execute("""
            INSERT INTO heroes (name,description)
            SELECT DISTINCT name,'' FROM characters WHERE name IS NOT NULL ON CONFLICT DO NOTHING;
            ALTER TABLE characters ADD COLUMN IF NOT EXISTS hero_id integer REFERENCES heroes(id);
            UPDATE characters c SET hero_id=h.id FROM heroes h WHERE c.name=h.name;
            ALTER TABLE characters ALTER COLUMN hero_id SET NOT NULL;
            ALTER TABLE characters ALTER COLUMN name DROP NOT NULL
        """)


def create(db, name, hp, mana, luck):
    key = db.execute("""INSERT INTO characters (hero_id,hp,mana,luck)
        SELECT id,%s,%s,%s FROM heroes WHERE name=%s RETURNING id""",
        (hp, mana, luck, name)).fetchone()[0]
    db.execute("INSERT INTO saves (character_id,health,energy) VALUES (%s,%s,%s)", (key,hp,mana))
    db.execute("INSERT INTO inventory (character_id,item_id) SELECT %s,id FROM items", (key,))
    return key


def load(db, key):
    from psycopg.rows import dict_row
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""SELECT s.*,c.hp,c.mana,c.luck,h.name FROM saves s
            JOIN characters c ON c.id=s.character_id JOIN heroes h ON h.id=c.hero_id
            WHERE s.character_id=%s""", (key,)).fetchone()


def inventory(db, key):
    return db.execute("""SELECT i.id,i.name,i.description,i.kind,i.effect FROM items i
        JOIN inventory v ON i.id=v.item_id WHERE v.character_id=%s AND v.quantity>0
        ORDER BY i.id""", (key,)).fetchall()


def store(state, heroes, awards):
    if psycopg is None:
        return False
    try:
        with connect() as db:
            setup(db, heroes, awards)
            key = state["character_id"]
            if key is None:
                key = create(db, state["name"], state["hp"], state["mana"], state["luck"])
            db.execute("""UPDATE saves SET step=%(step)s, location=%(location)s,
                health=%(health)s,energy=%(energy)s,clues=%(clues)s,
                finished=%(finished)s,saved_at=clock_timestamp()
                WHERE character_id=%(character_id)s""", dict(state, character_id=key))
            db.execute("UPDATE inventory SET quantity=0 WHERE character_id=%s", (key,))
            for name, *_ in state["items"]:
                db.execute("""UPDATE inventory SET quantity=1 WHERE character_id=%s
                    AND item_id=(SELECT id FROM items WHERE name=%s)""", (key,name))
            for name in state["earned"]:
                db.execute("""INSERT INTO character_achievements (character_id,achievement_id)
                    SELECT %s,id FROM achievements WHERE name=%s ON CONFLICT DO NOTHING""",
                    (key,name))
        state["character_id"] = key
        return True
    except psycopg.Error:
        return False


def restore():
    if psycopg is None:
        return None
    try:
        with connect() as db:
            if not db.execute("SELECT to_regclass('saves')").fetchone()[0]:
                return []
            parties = []
            for key, in db.execute("SELECT character_id FROM saves ORDER BY saved_at DESC"):
                state = load(db, key)
                state["items"] = [row[1:] for row in inventory(db,key)]
                state["earned"] = {row[0] for row in db.execute("""
                    SELECT a.name FROM achievements a JOIN character_achievements ca
                    ON ca.achievement_id=a.id WHERE ca.character_id=%s""", (key,))}
                parties.append(state)
            return parties
    except psycopg.Error:
        return None
