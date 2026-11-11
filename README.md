# Online Examination System with Cheating Detection

Final year project - Edwin Uche, Dept. of Computer Science, University of The Gambia.

## Structure
- config/     project settings, URLs, ASGI/WSGI
- users/      custom User model with roles (admin, lecturer, student)
- exams/      courses, exams, questions, attempts, answers
- detection/  flag events logged during exams (tab switch, copy/paste, fast answers)

## Setup
1. python -m venv venv, then activate it
2. pip install -r requirements.txt
3. Create a PostgreSQL database named exam_system
4. Copy .env.example to .env and fill in your values
5. python manage.py makemigrations users exams detection
6. python manage.py migrate
7. python manage.py createsuperuser
8. python manage.py runserver

Open http://127.0.0.1:8000/admin/ to add courses, exams and questions.
