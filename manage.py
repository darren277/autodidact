#!/usr/bin/env python3
"""
Database management script for the autodidact application.
"""
import json
import os
import sys

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from flask import Flask
from database import db
from models.lessons import Lesson, Module, Course, Notes, Media, Chat, Message
from models.user import User, CalendarEvent
from settings import POSTGRES_HOST, POSTGRES_PORT, POSTGRES_USER, POSTGRES_PASS, POSTGRES_DB, MASTER_ENCRYPTION_KEY, DATABASE_URI

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URI
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

import models.lessons  # noqa: E402,F401  (every table, for migrations)
import models.curriculum  # noqa: E402,F401
import models.quiz  # noqa: E402,F401
import models.user  # noqa: E402,F401
from flask_migrate import Migrate  # noqa: E402
Migrate(app, db, directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations"))


def upgrade_db():
    """Apply schema migrations (adopting a pre-migrations database first if needed)."""
    from utils.db_migrations import SchemaDriftError, upgrade_database
    with app.app_context():
        try:
            upgrade_database()
        except SchemaDriftError as e:
            print(f"ERROR: {e}")
            sys.exit(1)
    print("Database schema is up to date.")

def create_database():
    """Create the database if it doesn't already exist"""
    try:
        # Connect to PostgreSQL server (not to a specific database)
        conn = psycopg2.connect(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            user=POSTGRES_USER,
            password=POSTGRES_PASS,
            dbname='postgres',  # Connect to default postgres database
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)  # CREATE DATABASE can't run in a transaction
        cursor = conn.cursor()
        
        # Check if database exists
        cursor.execute("SELECT 1 FROM pg_catalog.pg_database WHERE datname = %s", (POSTGRES_DB,))
        exists = cursor.fetchone()
        
        if not exists:
            print(f"Creating database '{POSTGRES_DB}'...")
            cursor.execute(f'CREATE DATABASE "{POSTGRES_DB}"')
            print(f"Database '{POSTGRES_DB}' created successfully!")
        else:
            print(f"Database '{POSTGRES_DB}' already exists.")
            
        cursor.close()
        conn.close()
        
    except Exception as e:
        print(f"Error creating database: {e}")
        sys.exit(1)

def import_decks(folder=None):
    """Upsert quiz decks from JSON files (default: decks/). See lib/quiz/decks.py."""
    from pathlib import Path
    from lib.quiz.decks import import_decks as _import
    folder = Path(folder or os.path.join(os.path.dirname(os.path.abspath(__file__)), "decks"))
    if not folder.is_dir():
        print(f"No such folder: {folder}")
        sys.exit(1)
    with app.app_context():
        if 'deck' not in db.inspect(db.engine).get_table_names():
            print("The quiz tables don't exist yet. Run `python manage.py upgrade_db` first.")
            sys.exit(1)
        for r in _import(folder):
            extra = f", {r.duplicates} duplicate fronts skipped" if r.duplicates else ""
            print(f"{r.slug}: {r.added} added, {r.updated} updated, {r.retired} retired{extra}")
            for w in r.warnings:
                print(f"  warning: {w} (left unattached)")


def _owner_id(email):
    """The id of the user with this email (for --owner), exiting with a message if there's none."""
    if not email:
        return None
    user = User.query.filter(db.func.lower(User.email) == email.strip().lower()).first()
    if user is None:
        print(f"No user with email {email!r} (sign in once first, or use another --owner)")
        sys.exit(1)
    return user.id


def assign_instructor(args):
    """A lesson assignment takes precedence over the course default."""
    import argparse
    parser = argparse.ArgumentParser(prog="manage.py assign_instructor")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--course", type=int)
    target.add_argument("--lesson", type=int)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--email")
    choice.add_argument("--clear", action="store_true")
    opts = parser.parse_args(args)
    model, key = (Course, opts.course) if opts.course is not None else (Lesson, opts.lesson)
    with app.app_context():
        item = db.session.get(model, key)
        if item is None:
            parser.error(f"{model.__name__} {key} not found")
        if not opts.clear and not opts.email.strip():
            parser.error("Email required")
        item.instructor_id = None if opts.clear else _owner_id(opts.email)
        db.session.commit()
        print(f"{model.__name__} {key} instructor assignment: {opts.email or 'cleared'}")


def import_curriculum(args):
    """Import a curriculum bundle (JSON). See lib/edu/bundle.py and docs/CURRICULA.md."""
    import argparse
    from lib.edu.bundle import BundleError, import_bundle
    p = argparse.ArgumentParser(prog="manage.py import_curriculum")
    p.add_argument("file", help="bundle file (.json), or - for stdin")
    p.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    p.add_argument("--overwrite", action="store_true", help="apply the bundle even over rows edited here")
    p.add_argument("--source", help="source name (default: the bundle's own, else 'bundle')")
    p.add_argument("--instance", help="source instance, e.g. a base URL (default: the bundle's own)")
    p.add_argument("--owner", help="email of the user who owns the curriculum and the exams' draft quizzes")
    a = p.parse_args(args)
    try:
        text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
        bundle = json.loads(text)
    except (OSError, ValueError) as e:
        print(f"Can't read {a.file}: {e}")
        sys.exit(1)
    with app.app_context():
        try:
            result = import_bundle(bundle, source=a.source, instance=a.instance, owner_id=_owner_id(a.owner),
                                   overwrite=a.overwrite, dry_run=a.dry_run)
        except BundleError as e:
            print(e)
            sys.exit(1)
    print(result.summary())
    if result.course_ids:
        print("  course ids: " + ", ".join(map(str, result.course_ids))
              + (f"; curriculum id: {result.curriculum_id}" if result.curriculum_id else ""))


def import_openproject(args):
    """Import an OpenProject project (and its subprojects) as a curriculum. See lib/edu/op_import.py."""
    import argparse
    from lib.apis.openproject import OpenProjectClient, OpenProjectError
    from lib.edu.bundle import BundleError, import_bundle
    from lib.edu.op_import import project_to_bundle
    from settings import OPENPROJECT_API_KEY, OPENPROJECT_URL
    p = argparse.ArgumentParser(prog="manage.py import_openproject")
    p.add_argument("project", help="project id or identifier, e.g. anthropology or learning")
    p.add_argument("--url", default=OPENPROJECT_URL, help="OpenProject base URL (default: OPENPROJECT_URL)")
    p.add_argument("--owner", help="email of the user who owns the curriculum and the exams' draft quizzes")
    p.add_argument("--no-subprojects", action="store_true", help="import only this project, as one course")
    p.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    p.add_argument("--overwrite", action="store_true", help="apply OpenProject's version even over edits made here")
    p.add_argument("--save-bundle", metavar="FILE", help="also write the bundle that was built, to inspect or reuse")
    a = p.parse_args(args)
    try:
        client = OpenProjectClient(a.url, OPENPROJECT_API_KEY)
        bundle, warnings = project_to_bundle(client, a.project, subprojects=not a.no_subprojects)
    except OpenProjectError as e:
        print(e)
        sys.exit(1)
    if a.save_bundle:
        with open(a.save_bundle, "w", encoding="utf-8") as f:
            f.write(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n")
        print(f"Wrote {a.save_bundle}")
    with app.app_context():
        try:
            result = import_bundle(bundle, owner_id=_owner_id(a.owner), overwrite=a.overwrite, dry_run=a.dry_run)
        except BundleError as e:
            print(e)
            sys.exit(1)
    result.warnings[:0] = warnings
    print(result.summary())
    if result.course_ids:
        print("  course ids: " + ", ".join(map(str, result.course_ids))
              + (f"; curriculum id: {result.curriculum_id}" if result.curriculum_id else ""))


def export_curriculum(args):
    """Export courses or a curriculum as a bundle (JSON)."""
    import argparse
    from lib.edu.bundle import export_bundle
    from models.curriculum import Curriculum
    p = argparse.ArgumentParser(prog="manage.py export_curriculum")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--course", type=int, action="append", help="course id (repeatable)")
    g.add_argument("--curriculum", type=int, help="curriculum id")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.add_argument("--instance", default="", help="this autodidact's address, recorded in the bundle")
    a = p.parse_args(args)
    with app.app_context():
        if a.curriculum:
            cur = db.session.get(Curriculum, a.curriculum)
            if cur is None:
                print(f"No curriculum {a.curriculum}")
                sys.exit(1)
            bundle = export_bundle(curriculum=cur, instance=a.instance)
        else:
            courses = [db.session.get(Course, i) for i in a.course]
            missing = [i for i, c in zip(a.course, courses) if c is None]
            if missing:
                print("No course " + ", ".join(map(str, missing)))
                sys.exit(1)
            bundle = export_bundle(courses=courses, instance=a.instance)
    text = json.dumps(bundle, indent=2, ensure_ascii=False) + "\n"
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Wrote {a.output}")
    else:
        sys.stdout.write(text)


def create_tables():
    """Kept for existing scripts and the Makefile: the schema now comes from migrations."""
    upgrade_db()

def drop_tables():
    """Drop all database tables."""
    with app.app_context():
        try:
            # Drop tables in reverse dependency order to avoid foreign key issues
            # Or use CASCADE to force drop all dependent objects
            
            # Method 1: Drop with CASCADE (PostgreSQL specific)
            db.session.execute(db.text("DROP SCHEMA public CASCADE"))
            db.session.execute(db.text("CREATE SCHEMA public"))
            db.session.execute(db.text(f"GRANT ALL ON SCHEMA public TO {POSTGRES_USER}"))
            db.session.execute(db.text("GRANT ALL ON SCHEMA public TO public"))
            db.session.commit()
            print("All tables dropped successfully using CASCADE!")
            
        except Exception as e:
            print(f"Error dropping tables: {e}")
            # Fallback: Try dropping individual tables in dependency order
            try:
                print("Trying alternative drop method...")
                
                # Children before parents, plus Alembic's version table (so upgrade_db starts over)
                # and the retired legacy `quiz` table, in case this database predates migration 0003.
                tables_to_drop = [t.name for t in reversed(db.metadata.sorted_tables)]
                tables_to_drop += ['quiz', 'alembic_version']
                
                for table in tables_to_drop:
                    try:
                        db.session.execute(db.text(f"DROP TABLE IF EXISTS {table} CASCADE"))
                        print(f"Dropped table: {table}")
                    except Exception as table_error:
                        print(f"Warning: Could not drop table {table}: {table_error}")
                
                db.session.commit()
                print("All tables dropped successfully using individual drops!")
                
            except Exception as fallback_error:
                print(f"Fallback drop method also failed: {fallback_error}")
                print("You may need to manually drop tables or use database management tools.")
                raise

def _lo(statement, blooms_level, order):
    from models.curriculum import LearningObjective
    return LearningObjective(statement=statement, blooms_level=blooms_level, order=order)


def seed_example_data():
    """Seed the database with example data."""
    with app.app_context():
        if db.session.query(User).count() > 0:
            print("Database already seeded.")
            return

        # Create test user
        test_user = User.create_or_update(
            email="test@example.com",
            name="Test User",
            sub="test-user-123"
        )
        
        # Add a test API key (you should replace this with a real one for testing)
        test_api_key = "sk-test-key-for-development-only"
        test_user.set_api_key(test_api_key, MASTER_ENCRYPTION_KEY)
        
        print(f"Created test user: {test_user.email}")
        print("Note: Test user has a placeholder API key. Replace with a real key for actual testing.")
        
        # Create a sample course
        course = Course(title="Introduction to Programming", code="PROG 101", credits=3, estimated_hours=40,
                        rationale="For complete beginners who want to write small, useful Python programs.")
        db.session.add(course)
        db.session.commit()
        
        # Create a sample module
        module = Module(title="Python Basics", course_id=course.id)
        db.session.add(module)
        db.session.commit()
        
        # Create sample lessons
        lessons = [
            Lesson(
                title="Variables and Data Types",
                content="Learn about variables, strings, integers, and other data types in Python. Variables are containers for storing data values. In Python, you don't need to declare the type of a variable - Python automatically determines the type based on the value you assign.",
                module_id=module.id,
                estimated_time_hours=0,
                estimated_time_minutes=30,
                difficulty="beginner",
                tags='["Python", "Variables", "Data Types"]',
                objectives=[_lo("Understand what variables are", "understand", 1), _lo("Learn about different data types", "remember", 2), _lo("Practice creating and using variables", "apply", 3)],
                examples="```python\n# String variable\nname = 'John'\n\n# Integer variable\nage = 25\n\n# Float variable\nheight = 5.9\n\n# Boolean variable\nis_student = True\n```",
                exercises="1. Create a variable called 'city' and assign it the value 'New York'\n2. Create a variable called 'population' and assign it the value 8336817\n3. Print both variables using the print() function",
                overview="This lesson introduces the fundamental concept of variables and the basic data types in Python."
            ),
            Lesson(
                title="Control Flow",
                content="Understand if statements, loops, and control structures. Control flow determines the order in which your program's code executes. Python provides several control flow statements including if/elif/else, for loops, and while loops.",
                module_id=module.id,
                estimated_time_hours=0,
                estimated_time_minutes=45,
                difficulty="beginner",
                tags='["Python", "Control Flow", "Loops", "Conditionals"]',
                objectives=[_lo("Understand if/elif/else statements", "understand", 1), _lo("Learn about for and while loops", "remember", 2), _lo("Practice writing conditional logic", "apply", 3)],
                examples="```python\n# If statement\nif age >= 18:\n    print('Adult')\nelif age >= 13:\n    print('Teenager')\nelse:\n    print('Child')\n\n# For loop\nfor i in range(5):\n    print(i)\n```",
                exercises="1. Write a program that checks if a number is positive, negative, or zero\n2. Create a loop that prints the first 10 even numbers\n3. Write a program that finds the largest number in a list",
                overview="This lesson covers the essential control flow structures that allow you to make decisions and repeat code in Python."
            ),
            Lesson(
                title="Functions",
                content="Learn how to define and use functions in Python. Functions are reusable blocks of code that perform a specific task. They help organize code, make it more readable, and avoid repetition.",
                module_id=module.id,
                estimated_time_hours=1,
                estimated_time_minutes=0,
                difficulty="intermediate",
                tags='["Python", "Functions", "Code Organization"]',
                objectives=[_lo("Define and call functions", "apply", 1), _lo("Understand parameters and return values", "understand", 2), _lo("Learn about scope and local variables", "remember", 3)],
                examples="```python\n# Simple function\ndef greet(name):\n    return f'Hello, {name}!'\n\n# Function with multiple parameters\ndef add_numbers(a, b):\n    return a + b\n\n# Function with default parameters\ndef greet_with_title(name, title='Mr.'):\n    return f'Hello, {title} {name}!'\n```",
                exercises="1. Create a function that calculates the area of a circle\n2. Write a function that checks if a number is prime\n3. Create a function that reverses a string",
                overview="This lesson teaches you how to create and use functions to organize and reuse your code effectively."
            )
        ]
        
        for lesson in lessons:
            db.session.add(lesson)
        lessons[1].prerequisites.append(lessons[0])  # Control Flow requires Variables
        lessons[2].prerequisites.append(lessons[1])  # Functions requires Control Flow
        
        # Create sample calendar events
        from datetime import datetime, timedelta
        today = datetime.now()
        
        calendar_events = [
            CalendarEvent(
                user_id=test_user.id,
                title="Python Variables Review",
                description="Review session for Python variables and data types",
                event_type="study_session",
                start_datetime=today + timedelta(days=1, hours=14),
                end_datetime=today + timedelta(days=1, hours=15),
                location="Library Study Room A"
            ),
            CalendarEvent(
                user_id=test_user.id,
                title="Control Flow Exam",
                description="Mid-term exam on Python control flow concepts",
                event_type="exam",
                start_datetime=today + timedelta(days=3, hours=10),
                end_datetime=today + timedelta(days=3, hours=11, minutes=30),
                location="Computer Lab 101"
            ),
            CalendarEvent(
                user_id=test_user.id,
                title="Functions Lecture",
                description="Introduction to Python functions and their applications",
                event_type="lecture",
                start_datetime=today + timedelta(days=5, hours=9),
                end_datetime=today + timedelta(days=5, hours=10, minutes=30),
                location="Lecture Hall B"
            ),
            CalendarEvent(
                user_id=test_user.id,
                title="One-on-One Tutoring",
                description="Individual tutoring session on advanced Python concepts",
                event_type="one_on_one",
                start_datetime=today + timedelta(days=7, hours=15),
                end_datetime=today + timedelta(days=7, hours=16),
                location="Office 205"
            )
        ]
        
        for event in calendar_events:
            db.session.add(event)
        
        db.session.commit()
        print("Example data seeded successfully!")

def migrate_chat_history():
    """Migrate from old ChatHistory model to new Chat and Message models."""
    with app.app_context():
        try:
            # Check if old chat_history table exists
            from sqlalchemy import inspect
            inspector = inspect(db.engine)
            existing_tables = inspector.get_table_names()
            
            if 'chat_history' in existing_tables:
                print("Found old chat_history table. Starting migration...")
                
                # Get all old chat history records
                old_chat_histories = db.session.execute(
                    db.text("SELECT id, user_id, lesson_id, messages, created_at, updated_at FROM chat_history")
                ).fetchall()
                
                print(f"Found {len(old_chat_histories)} old chat history records to migrate.")
                
                for old_record in old_chat_histories:
                    try:
                        # Parse the old JSON messages
                        import json
                        old_messages = json.loads(old_record.messages) if old_record.messages else []
                        
                        # Create new Chat record
                        new_chat = Chat(
                            user_id=old_record.user_id,
                            lesson_id=old_record.lesson_id,
                            created_at=old_record.created_at,
                            updated_at=old_record.updated_at
                        )
                        db.session.add(new_chat)
                        db.session.flush()  # Get the new chat ID
                        
                        # Create Message records for each message
                        for msg_data in old_messages:
                            if isinstance(msg_data, dict) and 'type' in msg_data and 'content' in msg_data:
                                # Extract timestamp if available, otherwise use chat created_at
                                timestamp = msg_data.get('timestamp')
                                if timestamp:
                                    try:
                                        from datetime import datetime
                                        created_at = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                                    except:
                                        created_at = old_record.created_at
                                else:
                                    created_at = old_record.created_at
                                
                                new_message = Message(
                                    chat_id=new_chat.id,
                                    message_type=msg_data['type'],
                                    content=msg_data['content'],
                                    created_at=created_at
                                )
                                db.session.add(new_message)
                        
                        print(f"Migrated chat history for user {old_record.user_id}, lesson {old_record.lesson_id}")
                        
                    except Exception as e:
                        print(f"Error migrating chat history record {old_record.id}: {e}")
                        db.session.rollback()
                        continue
                
                # Commit all migrations
                db.session.commit()
                print("Migration completed successfully!")
                
                # Drop the old table
                print("Dropping old chat_history table...")
                db.session.execute(db.text("DROP TABLE chat_history CASCADE"))
                db.session.commit()
                print("Old chat_history table dropped successfully!")
                
            else:
                print("No old chat_history table found. Migration not needed.")
                
        except Exception as e:
            print(f"Error during migration: {e}")
            db.session.rollback()
            raise

def create_chat_tables():
    """Kept for existing scripts: the schema now comes from migrations."""
    upgrade_db()

def show_tables():
    """Show all tables and their contents."""
    with app.app_context():
        print("\n=== COURSES ===")
        courses = Course.query.all()
        for course in courses:
            print(f"ID: {course.id}, Title: {course.title}")
        
        print("\n=== MODULES ===")
        modules = Module.query.all()
        for module in modules:
            print(f"ID: {module.id}, Title: {module.title}, Course ID: {module.course_id}")
        
        print("\n=== LESSONS ===")
        lessons = Lesson.query.all()
        for lesson in lessons:
            print(f"ID: {lesson.id}, Title: {lesson.title}, Module ID: {lesson.module_id}")
        
        print("\n=== USERS ===")
        users = User.query.all()
        for user in users:
            print(f"ID: {user.id}, Email: {user.email}, Name: {user.name}")
        
        print("\n=== NOTES ===")
        notes = Notes.query.all()
        for note in notes:
            print(f"ID: {note.id}, Lesson ID: {note.lesson_id}, User ID: {note.user_id}")
        
        print("\n=== CHATS ===")
        chats = Chat.query.all()
        for chat in chats:
            print(f"ID: {chat.id}, User ID: {chat.user_id}, Lesson ID: {chat.lesson_id}, Messages: {len(chat.messages)}")
        
        print("\n=== MESSAGES ===")
        messages = Message.query.all()
        for message in messages:
            print(f"ID: {message.id}, Chat ID: {message.chat_id}, Type: {message.message_type}, Content: {message.content[:50]}...")
        
        print("\n=== CALENDAR EVENTS ===")
        events = CalendarEvent.query.all()
        for event in events:
            print(f"ID: {event.id}, Title: {event.title}, Type: {event.event_type}, Start: {event.start_datetime}, User ID: {event.user_id}")

if __name__ == '__main__':
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python manage.py <command>")
        print("  assign_instructor (--course ID | --lesson ID) (--email EMAIL | --clear)")
        print("Commands:")
        print("  upgrade_db - Apply schema migrations (create_tables is an alias)")
        print("  import_decks [folder] - Import quiz decks from JSON files (default: decks/)")
        print("  import_curriculum <file> [--dry-run] [--overwrite] - Import a curriculum bundle")
        print("  export_curriculum (--course ID ... | --curriculum ID) [-o FILE] - Export a bundle")
        print("  import_openproject <project> [--dry-run] [--owner EMAIL] - Import an OpenProject project")
        print("  drop_tables - Drop all database tables")
        print("  seed_data - Seed database with example data")
        print("  show_tables - Show all tables and their contents")
        print("  migrate_chat_history - Migrate from old ChatHistory to new Chat/Message models")
        sys.exit(1)
    
    command = sys.argv[1]
    
    if command == 'create_database':
        create_database()
    elif command in ('upgrade_db', 'create_tables', 'create_chat_tables'):
        upgrade_db()
    elif command == 'assign_instructor':
        assign_instructor(sys.argv[2:])
    elif command == 'import_decks':
        import_decks(sys.argv[2] if len(sys.argv) > 2 else None)
    elif command == 'import_curriculum':
        import_curriculum(sys.argv[2:])
    elif command == 'export_curriculum':
        export_curriculum(sys.argv[2:])
    elif command == 'drop_tables':
        drop_tables()
    elif command == 'seed_data':
        seed_example_data()
    elif command == 'show_tables':
        show_tables()
    elif command == 'migrate_chat_history':
        migrate_chat_history()
    elif command == 'import_openproject':
        import_openproject(sys.argv[2:])
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)

