# Putting the books on PythonAnywhere

Replace `yourusername` with your PythonAnywhere username everywhere below.

## Choose the account first

Free accounts made after 15 January 2026 have no MySQL, one web app that expires after a month unless you renew it, and 512 MB of space ([PythonAnywhere's list](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/)). A free account with SQLite is good for trying the site. For real records, use a paid account with MySQL.

## 1. Upload the code

On the **Files** tab upload the zip file. Then open a **Bash console**:

```bash
cd ~
unzip bakery-supply.zip
cd bakery-supply
```

## 2. Install

```bash
python3.13 -m venv ~/venvs/bakery
source ~/venvs/bakery/bin/activate
pip install -r requirements.txt            # with SQLite
pip install -r requirements-mysql.txt      # with MySQL, instead of the line above
```

If `python3.13` is not found, use `python3.12`, and choose the same version in step 6.

## 3. Create the database (MySQL only)

On the **Databases** tab set a MySQL password and create a database called `bakery`. Its full name becomes `yourusername$bakery`. Note the host address shown on that tab.

## 4. Fill in .env

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(60))"
nano .env
chmod 600 .env
```

Set at least:

```
DJANGO_SETTINGS_MODULE=config.settings.production
SECRET_KEY=the long text printed above
ALLOWED_HOSTS=yourusername.pythonanywhere.com
```

For MySQL also set these, keeping the single quotes:

```
DB_ENGINE=mysql
DB_NAME='yourusername$bakery'
DB_USER=yourusername
DB_PASSWORD='your-mysql-password'
DB_HOST=the host address from the Databases tab
```

The live settings keep `DEBUG` off, and the site will not start without a secret key and your own address.

## 5. Prepare the database and files

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py load_sample_data      # optional, placeholder prices
python manage.py collectstatic --noinput
python manage.py check --deploy
```

One warning about `SECURE_HSTS_SECONDS` is normal at this stage.

## 6. Create the web app

On the **Web** tab choose **Add a new web app**, then **Manual configuration** (not Django), then the Python version from step 2. Set:

| Setting | Value |
|---|---|
| Source code | `/home/yourusername/bakery-supply` |
| Virtualenv | `/home/yourusername/venvs/bakery` |
| Force HTTPS | On |

Under **Static files** add two rows:

| URL | Directory |
|---|---|
| `/static/` | `/home/yourusername/bakery-supply/staticfiles` |
| `/media/` | `/home/yourusername/bakery-supply/media` |

**Never add a row for `private_media`.** It holds proofs of payment, which only logged-in staff may open.

Open the **WSGI configuration file** linked on that page, delete everything in it, and paste:

```python
import sys

path = "/home/yourusername/bakery-supply"
if path not in sys.path:
    sys.path.insert(0, path)

from config.wsgi import application
```

Press **Reload**.

## 7. Check the live site

1. Open the site on a phone and log in.
2. Fill in Settings, including the opening cash and bank balances.
3. Record a small sale, check that the stock goes down and the PDF invoice opens.
4. Void the test sale.

## Email

Password reset emails need the `EMAIL_` lines in `.env`. With Gmail, use `smtp.gmail.com` and an app password. Until email works, an administrator can make set-password links on the Staff page.

## Updating the site later

```bash
cd ~/bakery-supply && source ~/venvs/bakery/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
```

Then press **Reload** on the Web tab. Do not overwrite `.env`, `media/`, `private_media/` or `db.sqlite3`.

## Backups

Download these every week and keep them somewhere else:

- SQLite: `db.sqlite3`
- MySQL: `mysqldump -u yourusername -h YOUR_DB_HOST -p --no-tablespaces 'yourusername$bakery' > backup.sql`
- Logo and proofs of payment: `media/` and `private_media/`

## If something goes wrong

| What you see | What to do |
|---|---|
| "Something went wrong" | Open the error log on the Web tab and read the last lines |
| No colours or pictures | Run `collectstatic` again and check the `/static/` row |
| Bad Request (400) | Add the address you are using to `ALLOWED_HOSTS`, then reload |
| Forgot the owner password | `python manage.py changepassword you@example.com` |
| "Access denied" from MySQL | Check `DB_USER`, `DB_PASSWORD` and `DB_HOST` in `.env` |

To run the tests with MySQL, first create a second database called `test_bakery` on the Databases tab and set `DB_TEST_NAME`. The tests run without this on SQLite.
