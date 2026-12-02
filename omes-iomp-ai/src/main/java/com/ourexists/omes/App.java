package com.ourexists.omes;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.PropertySource;
import org.springframework.web.client.RestClient;

import java.awt.*;
import java.net.HttpURLConnection;
import java.net.URI;

@SpringBootApplication
@MapperScan("com.ourexists.omes.ai.agent.chat.mapper")
@PropertySource(value = {"file:config/config.properties"})
public class App {

    public static void main(String[] args) {
        int port = Integer.parseInt(System.getProperty("server.port", "10011"));
        if (isAlreadyRunning(port)) {
            String url = "http://127.0.0.1:" + port + "/";
            openBrowser(url);
            System.exit(0);
        }
        SpringApplication.run(App.class, args);
    }

    private static boolean isAlreadyRunning(int port) {
        String url = "http://127.0.0.1:" + port + "/";
        try {
            HttpURLConnection conn = (HttpURLConnection) URI.create(url).toURL().openConnection();
            conn.setConnectTimeout(2000);
            conn.setReadTimeout(2000);
            conn.setRequestMethod("HEAD");
            int code = conn.getResponseCode();
            conn.disconnect();
            return code >= 200 && code < 400;
        } catch (Exception e) {
            return false;
        }
    }

    private static void openBrowser(String url) {
        try {
            if (Desktop.isDesktopSupported() && Desktop.getDesktop().isSupported(Desktop.Action.BROWSE)) {
                Desktop.getDesktop().browse(URI.create(url));
            } else {
                Runtime.getRuntime().exec(new String[]{"cmd", "/c", "start", "", url});
            }
        } catch (Exception ignored) {
        }
    }

    @Bean
    public RestClient restClient() {
        return RestClient.builder().build();
    }
}
