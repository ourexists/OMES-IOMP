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
        assertEquals("MOCK10000", MockEquipContract.deviceCode(MockEquipContract.DEFAULT_COUNT));
        assertEquals(10, MockEquipContract.lineCount(MockEquipContract.DEFAULT_COUNT));
        assertEquals(1, MockEquipContract.areaCount(MockEquipContract.DEFAULT_COUNT));
        assertEquals(100, MockEquipContract.lineCount(100_000));
        assertEquals(10, MockEquipContract.areaCount(100_000));
        assertEquals(0, MockEquipContract.lineOfDevice(0));
        assertEquals(0, MockEquipContract.lineOfDevice(999));
        assertEquals(1, MockEquipContract.lineOfDevice(1000));
        assertEquals("MOCK-A01", MockEquipContract.areaCode(1));
        assertEquals("MOCK-L001", MockEquipContract.lineCode(1));
    }

    @Test
    public void attributesDifferByDeviceAndMoveEveryStep() {
        double[] first = MockMqttPublisher.point(1, 0);
        double[] next = MockMqttPublisher.point(1, 1);
        double[] other = MockMqttPublisher.point(2, 0);
        assertTrue(first[0] != next[0]);
        assertTrue(first[1] != next[1]);
        assertTrue(first[2] != next[2]);
        assertTrue(first[0] != other[0]);
        assertTrue(first[1] != other[1]);
        assertTrue(first[2] != other[2]);
        assertEquals(16.1, first[0], 0.001);
        assertEquals(0.30, first[1], 0.001);
        assertEquals(5.0, first[2], 0.001);
        for (int device = 1; device <= 500; device++) {
            for (int step = 0; step < 8; step++) {
                assertTrue(MockMqttPublisher.point(device, step)[0] < Double.parseDouble(MockEquipContract.ALARM_TEMP_LIMIT));
            }
        }
    }

    @Test
    public void alarmAndOfflineStaySparseAndSticky() {
        int period = 10;
        int offlineHold = MockMqttPublisher.holdSteps(period, MockMqttPublisher.OFFLINE_HOLD_SECONDS);
        int alarmHold = MockMqttPublisher.holdSteps(period, MockMqttPublisher.ALARM_HOLD_SECONDS);
        assertTrue(offlineHold * period >= MockMqttPublisher.OFFLINE_HOLD_SECONDS);
        assertEquals(90.0, MockMqttPublisher.sample(250, 0, period)[0], 0.001);
        assertEquals(90.0, MockMqttPublisher.sample(250, alarmHold - 1, period)[0], 0.001);
        assertTrue(MockMqttPublisher.sample(250, alarmHold, period)[0] < 80);
        assertEquals(null, MockMqttPublisher.sample(400, 0, period));
        assertEquals(null, MockMqttPublisher.sample(400, offlineHold - 1, period));
        assertTrue(MockMqttPublisher.sample(400, offlineHold, period) != null);
        int alarm = 0;
        int silent = 0;
        for (int device = 1; device <= 10_000; device++) {
            if (MockMqttPublisher.sample(device, 0, period) == null) {
                silent++;
            } else if (MockMqttPublisher.alarming(device, 0, alarmHold)) {
                alarm++;
            }
        }
        assertTrue(alarm > 0 && alarm < 100);
        assertTrue(silent > 0 && silent < 80);
    }
}
