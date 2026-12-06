package com.example.webapp; // замените на свой пакет (тот же, что в манифесте)

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.webkit.*;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/**
 * Оболочка веб-приложения: показывает файлы из assets/www в WebView.
 *
 * Страница открывается по постоянному адресу https://app.example.invalid/ — его перехватывает
 * shouldInterceptRequest и отдаёт файлы из assets. Постоянный адрес нужен, чтобы localStorage
 * (данные пользователя) сохранялся между запусками. Сеть используется только для шрифтов Google Fonts.
 *
 * Мост в JavaScript (window.WebAppAndroid) даёт странице то, чего нет в WebView:
 *  - saveFile — сохранение файла (например, резервной копии) через системный диалог «Сохранить как»;
 *  - setBars — цвет полос состояния и навигации под тему страницы.
 * Выбор файла (<input type="file">) обрабатывает onShowFileChooser.
 */
public class MainActivity extends Activity {
    private static final String HOST = "app.example.invalid";
    /** Коды запросов к системным диалогам: сохранение копии и выбор файла. */
    private static final int REQ_SAVE = 1, REQ_OPEN = 2;

    private WebView web;
    /** Текст файла, ждущий, пока пользователь выберет, куда сохранить. */
    private String pendingSave;
    /** Ответ для <input type="file">, ждущий выбора файла. */
    private ValueCallback<Uri[]> pendingChooser;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(0xff000000);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setTextZoom(100);
        // Мост виден только нашей странице: наружу WebView не уходит (см. shouldOverrideUrlLoading)
        web.addJavascriptInterface(new Bridge(), "WebAppAndroid");
        web.setWebChromeClient(new WebChromeClient() {
            // confirm() и alert() показывает стандартный диалог WebChromeClient

            /** Выбор файла. Тип "*" — файловые менеджеры по-разному помечают .json. */
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (pendingChooser != null) pendingChooser.onReceiveValue(null);
                pendingChooser = cb;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                try {
                    startActivityForResult(i, REQ_OPEN);
                } catch (Exception e) {
                    pendingChooser = null;
                    cb.onReceiveValue(null);
                }
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            /** Отдаёт файлы приложения из assets/www; остальные адреса (шрифты) идут в сеть как обычно. */
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (!HOST.equals(u.getHost())) return null;
                String p = u.getPath();
                if (p == null || p.equals("/")) p = "/index.html";
                try {
                    InputStream in = getAssets().open("www" + p);
                    return new WebResourceResponse(mime(p), "utf-8", in);
                } catch (IOException e) {
                    return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", null, null);
                }
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return !HOST.equals(r.getUrl().getHost()); // наружу не уходим
            }
        });
        setContentView(web);
        if (state == null || web.restoreState(state) == null) web.loadUrl("https://" + HOST + "/");
    }

    /** MIME-тип по расширению файла. Допишите типы, которые использует приложение (woff2, json, mp3…). */
    private static String mime(String p) {
        if (p.endsWith(".html")) return "text/html";
        if (p.endsWith(".js")) return "text/javascript";
        if (p.endsWith(".css")) return "text/css";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".webmanifest")) return "application/manifest+json";
        return "application/octet-stream";
    }

    /** Методы, доступные из JavaScript. Вызываются в фоновом потоке WebView, поэтому работа с окном — через runOnUiThread. */
    private final class Bridge {
        /** Открывает диалог «Сохранить как»; запись файла — в onActivityResult. Ответ странице: window.onNativeSaved(true|false). */
        @JavascriptInterface public void saveFile(final String name, final String text) {
            runOnUiThread(() -> {
                pendingSave = text;
                Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("application/json").putExtra(Intent.EXTRA_TITLE, name);
                try {
                    startActivityForResult(i, REQ_SAVE);
                } catch (Exception e) {
                    pendingSave = null;
                    notifySaved(false);
                }
            });
        }

        /** Цвет полос состояния и навигации под тему страницы. color — '#rrggbb', dark — тёмная ли тема. */
        @JavascriptInterface public void setBars(final String color, final boolean dark) {
            runOnUiThread(() -> {
                int c;
                try { c = Color.parseColor(color); } catch (IllegalArgumentException e) { return; }
                getWindow().setStatusBarColor(c);
                getWindow().setNavigationBarColor(c);
                web.setBackgroundColor(c);
                // Светлая тема — тёмные значки на полосах (Android 6+ для состояния, 8+ для навигации)
                int flags = 0;
                if (!dark && Build.VERSION.SDK_INT >= 23) flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                if (!dark && Build.VERSION.SDK_INT >= 26) flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                getWindow().getDecorView().setSystemUiVisibility(flags);
            });
        }
    }

    /** Сообщает странице результат сохранения файла. */
    private void notifySaved(boolean ok) {
        web.evaluateJavascript("window.onNativeSaved && window.onNativeSaved(" + ok + ")", null);
    }

    /** Результаты системных диалогов: запись текста в выбранный файл и передача выбранного файла в <input type="file">. */
    @Override protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        Uri uri = (res == RESULT_OK && data != null) ? data.getData() : null;
        if (req == REQ_SAVE) {
            String text = pendingSave;
            pendingSave = null;
            boolean ok = false;
            if (uri != null && text != null) {
                // "wt" — перезаписать файл целиком, если пользователь выбрал существующий
                try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                    if (out != null) { out.write(text.getBytes(StandardCharsets.UTF_8)); ok = true; }
                } catch (Exception e) {
                    ok = false;
                }
            }
            notifySaved(ok);
        } else if (req == REQ_OPEN && pendingChooser != null) {
            pendingChooser.onReceiveValue(uri != null ? new Uri[] { uri } : null);
            pendingChooser = null;
        }
    }

    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
    @Override protected void onPause() { web.onPause(); super.onPause(); }
    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onSaveInstanceState(Bundle b) { super.onSaveInstanceState(b); web.saveState(b); }
    @Override protected void onDestroy() { web.destroy(); super.onDestroy(); }
}
