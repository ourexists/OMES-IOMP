package com.ourexists.omes.ai.shared.service;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PortalPlantProxyServiceTest {

    @Test
    void healthLineUsesDescWhenPresent() {
        String line = PortalPlantProxyService.healthLine(Map.of(
                "sn", "EQ-01",
                "score", 62,
                "healthLevel", 2,
                "healthLevelDesc", "预警",
                "alarmCount", 3,
                "statTime", "2026-12-01 08:00:00"));
        assertTrue(line.contains("EQ-01"));
        assertTrue(line.contains("62"));
        assertTrue(line.contains("预警"));
        assertTrue(line.contains("3"));
    }

    @Test
    void healthLineMapsLevelCode() {
        String line = PortalPlantProxyService.healthLine(Map.of("sn", "EQ-02", "healthLevel", 3, "score", 10));
        assertTrue(line.contains("故障"));
    }

    @Test
    void collectScenesFlattensChildren() {
        Map<String, Object> child = Map.of("name", "一号泵站", "selfCode", "WS-01");
        Map<String, Object> root = Map.of("name", "厂区", "selfCode", "ROOT", "children", List.of(child));
        java.util.ArrayList<String> scenes = new java.util.ArrayList<>();
        PortalPlantProxyService.collectScenes(List.of(root), scenes);
        assertEquals(List.of("厂区 ROOT", "一号泵站 WS-01"), scenes);
    }

    @Test
    void briefSkipsNestedValuesAndKeepsCount() {
        String text = PortalRows.brief("网关", List.of(
                Map.of("serverName", "gw-1", "protocol", "MQTT", "params", Map.of("uri", "secret"))), 8,
                "serverName", "protocol", "params");
        assertTrue(text.startsWith("网关 1 条"));
        assertTrue(text.contains("serverName=gw-1"));
        assertTrue(text.contains("protocol=MQTT"));
        assertTrue(!text.contains("secret"));
    }

    @Test
    void labelUsesKnownCode() {
        assertEquals("严重", PortalRows.label(2, "轻微", "一般", "严重", "故障"));
        assertEquals("9", PortalRows.label(9, "轻微", "一般"));
    }
}
