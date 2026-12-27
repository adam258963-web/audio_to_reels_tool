@echo off
chcp 65001 >nul
echo Installing required Python packages...
python -m pip install -r requirements.txt
echo Starting Audio to Reels GUI...
python audio_to_reels_gui.py
pause
