package com.ourexists.omes.ai.shared.service;

import com.ourexists.omes.ai.config.AgentProperties;
import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PortalDeviceDataProxyServiceTest {

    private final PortalDeviceDataProxyService service =
            new PortalDeviceDataProxyService(new PortalHttpClient(null, new AgentProperties()));

    @Test
    void equipQueryUsesSelfCodeOnlyWhenKeywordLooksLikeCode() {
        Map<String, Object> query = service.buildEquipQuery("EQ-01", 10);
        assertEquals("EQ-01", query.get("selfCode"));
        assertFalse(query.containsKey("name"));
    }

    @Test
    void equipQueryUsesNameOnlyWhenKeywordHasChineseOrWhitespace() {
        Map<String, Object> chinese = service.buildEquipQuery("一号风机", 10);
        assertEquals("一号风机", chinese.get("name"));
        assertFalse(chinese.containsKey("selfCode"));

        Map<String, Object> spaced = service.buildEquipQuery("EQ 01", 10);
        assertEquals("EQ 01", spaced.get("name"));
        assertFalse(spaced.containsKey("selfCode"));
    }

    @Test
    void countQuestionDoesNotFilterTheLedger() {
        String keyword = service.deviceKeyword("现在有多少台设备", Map.of());
        Map<String, Object> query = service.buildEquipQuery(keyword, 10);
        assertFalse(query.containsKey("name"));
        assertFalse(query.containsKey("selfCode"));
    }

    @Test
    void namedEquipStillFiltersTheLedger() {
        String keyword = service.deviceKeyword("现在有多少台设备", Map.of("equipSn", "EQ-01"));
        Map<String, Object> query = service.buildEquipQuery(keyword, 10);
        assertEquals("EQ-01", query.get("selfCode"));
    }

    @Test
    void inspectionQueryReplacesDaysWithRecordTimeRange() {
        Map<String, Object> query = service.buildInspectRecordQuery("一号风机", 10, 7);
        assertFalse(query.containsKey("days"));
        assertEquals("一号风机", query.get("equipName"));
        assertTrue(query.get("recordTimeStart") instanceof String);
        assertTrue(query.get("recordTimeEnd") instanceof String);
        assertTrue(query.get("recordTimeStart").toString().compareTo(query.get("recordTimeEnd").toString()) <= 0);
    }
}
