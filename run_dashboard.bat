@echo off
cd /d "C:\Users\white\Projects\Github\timowhit\Trading-Bot"
pip install -r requirements.txt
python Trading_Bot_Dashboard.py
rem Keep the window open so an error can be read
if errorlevel 1 pause
