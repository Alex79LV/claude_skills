#!/bin/bash
# Сборка APK из веб-приложения (Git Bash): TOOLS=<папка с jdk/ bt/ pf/> WEB=<папка веб-приложения> OUT=<путь к APK> bash build.sh
# Лежит рядом с AndroidManifest.xml, res/, src/. Инструменты: JDK 17, build-tools 35, platform 35 — каждый в своей папке.
# WEB копируется в assets/www целиком: держите там только файлы приложения.
# Первый запуск создаёт ключ подписи в signing/ и случайный пароль. Сохраните signing/ — без неё обновление не встанет поверх.
set -e
cd "$(dirname "$0")"
: "${TOOLS:?укажите TOOLS}" "${WEB:?укажите WEB}" "${OUT:?укажите OUT}"
WEB=$(cd "$WEB" && pwd); OUT=$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")
J=$(cygpath -m "$(echo "$TOOLS"/jdk/*)"); BT=$(cygpath -m "$(echo "$TOOLS"/bt/*)"); AJ=$(cygpath -m "$(echo "$TOOLS"/pf/*)")/android.jar
O=build; rm -rf $O; mkdir -p $O/classes $O/dex $O/assets/www
cp -r "$WEB"/. $O/assets/www/
"$BT/aapt2.exe" compile --dir res -o $O/res.zip
"$BT/aapt2.exe" link -I "$AJ" --manifest AndroidManifest.xml -o $O/base.apk $O/res.zip
"$J/bin/javac" -encoding UTF-8 -source 11 -target 11 -Xlint:-options -nowarn -cp "$AJ" -d $O/classes $(find src -name "*.java")
"$J/bin/java" -cp "$BT/lib/d8.jar" com.android.tools.r8.D8 --release --min-api 24 --lib "$AJ" --output $O/dex $(find $O/classes -name '*.class')
"$J/bin/jar" --update --file $O/base.apk -C $O/dex classes.dex -C $O assets
"$BT/zipalign.exe" -f -p 4 $O/base.apk $O/aligned.apk
if [ ! -f signing/app.jks ]; then
  mkdir -p signing
  python -c "import secrets;print(secrets.token_urlsafe(24),end='')" > signing/password.txt
  "$J/bin/keytool" -genkeypair -keystore signing/app.jks -storetype PKCS12 -storepass:file signing/password.txt -alias app -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=WebApp"
fi
"$J/bin/java" -jar "$BT/lib/apksigner.jar" sign --ks signing/app.jks --ks-pass file:signing/password.txt --out "$OUT" $O/aligned.apk
rm -f "$OUT".idsig
"$J/bin/java" -jar "$BT/lib/apksigner.jar" verify -v "$OUT" | head -6
"$BT/zipalign.exe" -c -p 4 "$OUT" && echo aligned
"$BT/aapt2.exe" dump badging "$OUT" | grep -E '^(package|minSdk|sdkVersion|targetSdk|application:|launchable|uses-perm)'
unzip -l "$OUT" | tail -3
