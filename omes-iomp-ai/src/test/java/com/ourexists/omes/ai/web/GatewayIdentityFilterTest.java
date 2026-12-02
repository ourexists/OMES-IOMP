package com.ourexists.omes.ai.web;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class GatewayIdentityFilterTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void prefersUserIdFromGatewayHeader() throws Exception {
        String header = URLEncoder.encode("{\"userInfo\":{\"id\":\"u1\",\"username\":\"alice\"}}", StandardCharsets.UTF_8);
        assertEquals("u1", GatewayIdentityFilter.operatorFromHeader(header, objectMapper));
    }

    @Test
    void fallsBackToUsername() throws Exception {
        String header = URLEncoder.encode("{\"userInfo\":{\"username\":\"alice\"}}", StandardCharsets.UTF_8);
        assertEquals("alice", GatewayIdentityFilter.operatorFromHeader(header, objectMapper));
    }

    @Test
    void ignoresAHeaderThatIsNotTheGatewayUser() {
        assertNull(GatewayIdentityFilter.operatorFromHeader("not-json", objectMapper));
        assertNull(GatewayIdentityFilter.operatorFromHeader(null, objectMapper));
    }
}
