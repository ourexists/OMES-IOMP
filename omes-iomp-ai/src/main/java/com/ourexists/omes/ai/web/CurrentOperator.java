package com.ourexists.omes.ai.web;

import org.springframework.web.context.request.RequestAttributes;
import org.springframework.web.context.request.RequestContextHolder;

public final class CurrentOperator {

    private CurrentOperator() {
    }

    public static String id() {
        RequestAttributes attrs = RequestContextHolder.getRequestAttributes();
        if (attrs == null) {
            return "anonymous";
        }
        Object value = attrs.getAttribute(GatewayIdentityFilter.OPERATOR_ATTR, RequestAttributes.SCOPE_REQUEST);
        if (value == null || String.valueOf(value).isBlank()) {
            return "anonymous";
        }
        return String.valueOf(value).trim();
    }
}
