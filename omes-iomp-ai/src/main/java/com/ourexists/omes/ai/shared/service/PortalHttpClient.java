package com.ourexists.omes.ai.shared.service;

import com.ourexists.omes.ai.config.AgentProperties;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpHeaders;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Enumeration;
import java.util.Map;

@Component
public class PortalHttpClient {

    private final RestClient restClient;
    private final AgentProperties properties;

    public PortalHttpClient(RestClient restClient, AgentProperties properties) {
        this.restClient = restClient;
        this.properties = properties;
    }

    public Map<String, Object> post(String path, Object body) {
        String url = trimEndSlash(properties.getPortalBaseUrl()) + path;
        return restClient.post()
                .uri(url)
                .headers(headers -> headers.addAll(forwardHeaders()))
                .body(body)
                .retrieve()
                .body(new ParameterizedTypeReference<>() {
                });
    }

    public Map<String, Object> get(String path, Map<String, ?> query) {
        String url = trimEndSlash(properties.getPortalBaseUrl()) + path + queryString(query);
        return restClient.get()
                .uri(url)
                .headers(headers -> headers.addAll(forwardHeaders()))
                .retrieve()
                .body(new ParameterizedTypeReference<>() {
                });
    }

    private HttpHeaders forwardHeaders() {
        HttpHeaders headers = new HttpHeaders();
        ServletRequestAttributes attrs = (ServletRequestAttributes) RequestContextHolder.getRequestAttributes();
        if (attrs == null) {
            return headers;
        }
        HttpServletRequest request = attrs.getRequest();
        copyHeaderIfPresent(request, headers, "Authorization");
        copyHeaderIfPresent(request, headers, "token");
        copyHeaderIfPresent(request, headers, "access-token");
        copyHeaderIfPresent(request, headers, "era-token");
        copyHeaderIfPresent(request, headers, "x-route-tenant");
        copyXHeaders(request, headers);
        return headers;
    }

    private void copyHeaderIfPresent(HttpServletRequest request, HttpHeaders headers, String name) {
        String value = request.getHeader(name);
        if (value != null && !value.trim().isEmpty()) {
            headers.add(name, value);
        }
    }

    private void copyXHeaders(HttpServletRequest request, HttpHeaders headers) {
        Enumeration<String> names = request.getHeaderNames();
        if (names == null) {
            return;
        }
        while (names.hasMoreElements()) {
            String name = names.nextElement();
            if (name != null && name.toLowerCase().startsWith("x-") && !headers.containsHeader(name)) {
                copyHeaderIfPresent(request, headers, name);
            }
        }
    }

    private String queryString(Map<String, ?> query) {
        if (query == null || query.isEmpty()) {
            return "";
        }
        StringBuilder builder = new StringBuilder();
        for (Map.Entry<String, ?> entry : query.entrySet()) {
            if (entry.getKey() == null || entry.getValue() == null) {
                continue;
            }
            String value = String.valueOf(entry.getValue()).trim();
            if (value.isEmpty()) {
                continue;
            }
            builder.append(builder.isEmpty() ? '?' : '&');
            builder.append(URLEncoder.encode(entry.getKey(), StandardCharsets.UTF_8));
            builder.append('=');
            builder.append(URLEncoder.encode(value, StandardCharsets.UTF_8));
        }
        return builder.toString();
    }

    private String trimEndSlash(String value) {
        if (value == null || value.isEmpty()) {
            return "";
        }
        if (value.endsWith("/")) {
            return value.substring(0, value.length() - 1);
        }
        return value;
    }
}
