@echo off
chcp 65001 >nul
echo Открываю порт 8000 для Blood Arena (нужны права администратора)...
netsh advfirewall firewall add rule name="Blood Arena 8000" dir=in action=allow protocol=TCP localport=8000 profile=private,public
echo Готово. Если появилась ошибка — запустите этот файл правой кнопкой "От имени администратора".
pause
