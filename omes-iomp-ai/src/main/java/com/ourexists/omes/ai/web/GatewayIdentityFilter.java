package com.ourexists.omes.ai.web;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.ourexists.omes.ai.config.GatewayIdentityProperties;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.util.AntPathMatcher;
import org.springframework.util.StringUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;

/**
 * 只信任网关传入的身份头，不依赖 era 的资源服务。
 * 头约定与 SAS 一致：x-omes-internal-key、x-route-era-user。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20)
public class GatewayIdentityFilter extends OncePerRequestFilter {

    public static final String OPERATOR_ATTR = "ai.operatorId";
    static final String USER_HEADER = "x-route-era-user";
    static final String KEY_HEADER = "x-omes-internal-key";

    private final GatewayIdentityProperties properties;
    private final ObjectMapper objectMapper;
    private final AntPathMatcher pathMatcher = new AntPathMatcher();

    public GatewayIdentityFilter(GatewayIdentityProperties properties, ObjectMapper objectMapper) {
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain filterChain)
            throws ServletException, IOException {
        if (!isPublic(request) && !internalKeyMatches(request)) {
            response.setStatus(HttpServletResponse.SC_OK);
            response.setCharacterEncoding(StandardCharsets.UTF_8.name());
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            objectMapper.writeValue(response.getWriter(), ApiResponse.fail(405, "invalid internal service key"));
            return;
        }
        String operator = operatorFromHeader(request.getHeader(USER_HEADER), objectMapper);
        if (operator != null) {
            request.setAttribute(OPERATOR_ATTR, operator);
        }
        filterChain.doFilter(request, response);
    }

    static String operatorFromHeader(String headerValue, ObjectMapper objectMapper) {
        if (!StringUtils.hasText(headerValue) || objectMapper == null) {
            return null;
        }
        try {
            String json = URLDecoder.decode(headerValue.trim(), StandardCharsets.UTF_8);
            JsonNode user = objectMapper.readTree(json).path("userInfo");
            String id = user.path("id").asText("");
            if (StringUtils.hasText(id)) {
                return id.trim();
            }
            String username = user.path("username").asText("");
            return StringUtils.hasText(username) ? username.trim() : null;
        } catch (Exception ex) {
            return null;
        }
    }

    private boolean internalKeyMatches(HttpServletRequest request) {
        String configured = properties.getInternalServiceKey();
        if (!StringUtils.hasText(configured)) {
            return true;
        }
        return configured.equals(request.getHeader(KEY_HEADER));
    }

    private boolean isPublic(HttpServletRequest request) {
        String path = request.getServletPath();
        if (!StringUtils.hasText(path)) {
            path = request.getRequestURI();
        }
        if (properties.getPublicPaths() == null) {
            return false;
        }
        for (String pattern : properties.getPublicPaths()) {
            if (StringUtils.hasText(pattern) && pathMatcher.match(pattern.trim(), path)) {
                return true;
            }
        }
        return false;
    }
}
