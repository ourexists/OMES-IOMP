package com.ourexists.omes.mock;

import com.ourexists.omes.device.mock.MockEquipContract;
import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class MockEquipPayloadTest {

    @Test
    public void payloadMatchesFlatMqttKeysAndDeviceLayout() {
        String json = MockEquipPayload.json("MOCK0001", "2026-12-03T16:00:00+08:00", 1, 21.5, 0.4, 1.2);
        assertTrue(json.contains("\"code\":\"MOCK0001\""));
        assertTrue(json.contains("\"time\":\"2026-12-03T16:00:00+08:00\""));
        assertTrue(json.contains("\"run\":1"));
        assertTrue(json.contains("\"temp\":21.5"));
        assertTrue(json.contains("\"pressure\":0.4"));
        assertTrue(json.contains("\"level\":1.2"));

        assertEquals("MOCK0001", MockEquipContract.deviceCode(1));
        assertEquals("MOCK1000", MockEquipContract.deviceCode(MockEquipContract.DEFAULT_COUNT));
        assertEquals(100, MockEquipContract.lineCount(1000));
        assertEquals(10, MockEquipContract.areaCount(1000));
        assertEquals(0, MockEquipContract.lineOfDevice(0));
        assertEquals(0, MockEquipContract.lineOfDevice(9));
        assertEquals(1, MockEquipContract.lineOfDevice(10));
        assertEquals("MOCK-A01", MockEquipContract.areaCode(1));
        assertEquals("MOCK-L001", MockEquipContract.lineCode(1));
    }

    @Test
    public void attributesMoveEveryPublishStep() {
        double[] first = MockMqttPublisher.point(1, 0);
        double[] next = MockMqttPublisher.point(1, 1);
        assertTrue(first[0] != next[0]);
        assertTrue(first[1] != next[1]);
        assertTrue(first[2] != next[2]);
        assertEquals(21.0, first[0], 0.001);
        assertEquals(0.35, first[1], 0.001);
        assertEquals(1.0, first[2], 0.001);
    }
}
