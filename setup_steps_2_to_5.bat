@echo off
REM Shoaib - Steps 2-5 of SHOAIB_RUNBOOK.md. Run from Anaconda Prompt (Miniconda3), NOT plain cmd.
REM Before running: copy building_heights_pipeline_v1.0.zip to D:\obh\ and extract it there.
REM Change D: below if your free-space drive has another letter.
D:
if not exist D:\obh\raw mkdir D:\obh\raw
if not exist D:\obh\boundaries mkdir D:\obh\boundaries
if not exist D:\obh\work mkdir D:\obh\work
cd \obh\building_heights_pipeline || (echo Folder D:\obh\building_heights_pipeline not found - extract the zip first & exit /b 1)
call conda env create -f environment.yml
call conda activate obh
python -m pytest -q tests
echo.
echo EXPECTED: last line says "13 passed". If not, screenshot to Shreyas and STOP.
echo Next: earthengine authenticate  (Step 6), then copy config.yaml here and set the project id (Step 9).
