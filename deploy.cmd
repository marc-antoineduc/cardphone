@echo off
rem Lance deploy.ps1 en autorisant les scripts pour CETTE execution seulement
rem (-ExecutionPolicy Bypass ne change aucun reglage de Windows).
rem Double-clique sur ce fichier pour envoyer CardPhone au Cardputer Zero.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy.ps1"
pause
