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
        int count = MockEquipContract.DEFAULT_COUNT;
        int offlineHold = MockMqttPublisher.holdSteps(period, MockMqttPublisher.OFFLINE_HOLD_SECONDS);
        int alarmHold = MockMqttPublisher.holdSteps(period, MockMqttPublisher.ALARM_HOLD_SECONDS);
        assertTrue(offlineHold * period >= MockMqttPublisher.OFFLINE_HOLD_SECONDS);
        assertTrue(alarmHold * period >= MockMqttPublisher.ALARM_HOLD_SECONDS);
        assertEquals(null, MockMqttPublisher.sample(400, 0, period, count));
        assertEquals(null, MockMqttPublisher.sample(400, offlineHold - 1, period, count));
        assertTrue(MockMqttPublisher.sample(400, offlineHold, period, count) != null);

        int alarm = 0;
        int silent = 0;
        int sameNextHour = 0;
        boolean hourStable = true;
        int hot = -1;
        for (int device = 1; device <= count; device++) {
            boolean now = MockMqttPublisher.alarming(device, 0, alarmHold, count);
            boolean end = MockMqttPublisher.alarming(device, alarmHold - 1, alarmHold, count);
            boolean next = MockMqttPublisher.alarming(device, alarmHold, alarmHold, count);
            if (now != end) {
                hourStable = false;
            }
            if (now && next) {
                sameNextHour++;
            }
            if (now) {
                alarm++;
                if (hot < 0 && !next
                        && MockMqttPublisher.sample(device, 0, period, count) != null
                        && MockMqttPublisher.sample(device, alarmHold - 1, period, count) != null
                        && MockMqttPublisher.sample(device, alarmHold, period, count) != null) {
                    hot = device;
                }
            }
            if (MockMqttPublisher.sample(device, 0, period, count) == null) {
                silent++;
            }
        }
        assertTrue(hourStable);
        assertTrue(hot > 0);
        assertTrue(alarm >= 5 && alarm <= 10);
        assertTrue(sameNextHour < alarm);
        assertTrue(silent > 0 && silent < 80);
        assertEquals(90.0, MockMqttPublisher.sample(hot, 0, period, count)[0], 0.001);
        assertEquals(90.0, MockMqttPublisher.sample(hot, alarmHold - 1, period, count)[0], 0.001);
        assertTrue(MockMqttPublisher.sample(hot, alarmHold, period, count)[0] < 80);
    }
}
