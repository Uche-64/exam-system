# Putting the system online (Render, free plan)

## A. On your PC (once)
1. Copy this update into your project, replacing files when asked.
   Your `config/settings.py` is replaced: it keeps your LOGIN_* and CSRF lines.
2. In `exam_system` (venv on): `pip install -r requirements.txt`
3. Run `python manage.py test`. Everything should pass.
4. In `exam_frontend`: `.\build_for_server.ps1`
   This builds the React app and copies it to `exam_system\frontend_dist`.
5. Check it locally: `python manage.py runserver`, open http://127.0.0.1:8000/
   You should see the React login page (not the old Django one).

## B. Put the code on GitHub
The repository must be the `exam_system` folder (the one with manage.py and render.yaml).
Make sure `frontend_dist` is included and `.env` is NOT.
    git add .
    git commit -m "Prepare for deployment"
    git push

## C. Create the site on Render
1. Sign up at render.com with your GitHub account.
2. New > Blueprint > pick your repository. Render reads `render.yaml`.
3. When asked, type a strong password for DJANGO_SUPERUSER_PASSWORD. Click Apply.
4. Wait for the build to finish. Your address looks like https://exam-system.onrender.com
5. Open /admin on that address and log in as `admin`.
   Set your admin user's Role to Administrator.

## D. Add courses, questions and students
The free plan has no shell, so run the commands from your PC against the online database:
1. Render dashboard > exam-db > copy the External Database URL (keep it secret).
2. In PowerShell (venv on, inside exam_system):
       $env:DATABASE_URL = "paste-the-url-here"
       python manage.py import_questions sample_data\questions_sample.csv --course CSC315
       python manage.py create_pilot_users --count 10 --course CSC315
       Remove-Item Env:DATABASE_URL
   Create the CSC315 course (and a lecturer) in the online /admin first.
3. `create_pilot_users` writes pilot_credentials.csv. Give each student one login.
   Do not commit or share the whole file.

## E. Pilot day
- Open the site 10 minutes before the exam so the free server is awake.
- Ask students to log in 5-10 minutes early (logging in is the slow step on the free plan).
- Tell students what is recorded: tab switches, fullscreen exits, copy/paste attempts, answer timing.
- Afterwards, download the CSV from the lecturer page. The free database expires after about 30 days.
