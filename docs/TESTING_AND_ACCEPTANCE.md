# Testing and acceptance

Install the development dependencies and run the automated Django and PanelSight suites with pytest-django:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q
```

The default pytest configuration includes `inspection/tests.py` and the original engine tests. The Tk UI smoke test is separate and requires a graphical Windows desktop:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\ui -q -o addopts=""
```

For a manual local startup and browser check, run `.\.venv\Scripts\python.exe manage.py runserver`; the required worker starts under the server supervisor. Do not run live provider tests without ABB authorization and approved test images.

In the current checkout, these runtime checks could not be executed: `.venv\pyvenv.cfg` points to `C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe`, which is missing, and `py -0p` reports no installed Python interpreters. Restore that base Python installation before running acceptance checks.
