package com.ourexists.omes.mock;

import com.ourexists.omes.device.mock.MockEquipContract;
import jakarta.annotation.PreDestroy;
import org.eclipse.paho.client.mqttv3.MqttClient;
import org.eclipse.paho.client.mqttv3.MqttConnectOptions;
import org.eclipse.paho.client.mqttv3.MqttException;
import org.eclipse.paho.client.mqttv3.MqttMessage;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;

/**
 * 每轮按 MOCK0001 起发布 count 台设备。约一成停机，其余运行。
 * 温度、压力、液位按轮次步进，避免和发布周期取模后停在同一个值。
 */
@Component
public class MockMqttPublisher implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(MockMqttPublisher.class);
    private static final ZoneOffset ZONE = ZoneOffset.ofHours(8);

    @Value("${omes.mock.broker}")
    private String broker;

    @Value("${omes.mock.topic}")
    private String topic;

    @Value("${omes.mock.username:}")
    private String username;

    @Value("${omes.mock.password:}")
    private String password;

    @Value("${omes.mock.count}")
    private int count;

    @Value("${omes.mock.period-seconds}")
    private int periodSeconds;

    private volatile boolean running = true;
    private Thread worker;

    @Override
    public void run(ApplicationArguments args) {
        worker = new Thread(this::loop, "mock-mqtt");
        worker.start();
    }

    @PreDestroy
    public void stop() {
        running = false;
        if (worker != null) {
            worker.interrupt();
        }
    }

    private void loop() {
        while (running && !Thread.currentThread().isInterrupted()) {
            MqttClient client = null;
            try {
                client = connect();
                log.info("mock mqtt connected broker={} topic={} devices={}", broker, topic, count);
                while (running && client.isConnected()) {
                    long start = System.currentTimeMillis();
                    int round = (int) (start / 1000L);
                    publishRound(client, round);
                    long sleep = periodSeconds * 1000L - (System.currentTimeMillis() - start);
                    if (sleep > 0) {
                        Thread.sleep(sleep);
                    }
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return;
            } catch (Exception e) {
                log.warn("mock mqtt failed, retry in 5s: {}", e.getMessage());
                try {
                    Thread.sleep(5000);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    return;
                }
            } finally {
                close(client);
            }
        }
    }

    private MqttClient connect() throws MqttException {
        MqttClient client = new MqttClient(broker, "omes_mock_equip");
        MqttConnectOptions options = new MqttConnectOptions();
        if (StringUtils.hasText(username) && StringUtils.hasText(password)) {
            options.setUserName(username);
            options.setPassword(password.toCharArray());
        }
        options.setAutomaticReconnect(false);
        options.setCleanSession(true);
        options.setConnectionTimeout(10);
        options.setKeepAliveInterval(30);
        client.connect(options);
        return client;
    }

    private void publishRound(MqttClient client, int round) throws MqttException {
        long start = System.currentTimeMillis();
        for (int i = 1; i <= count; i++) {
            int run = i % 10 == 0 ? 0 : 1;
            int step = round / Math.max(periodSeconds, 1);
            double[] point = point(i, step);
            String time = OffsetDateTime.now(ZONE).toString();
            byte[] body = MockEquipPayload.json(
                    MockEquipContract.deviceCode(i), time, run, point[0], point[1], point[2])
                    .getBytes(StandardCharsets.UTF_8);
            MqttMessage message = new MqttMessage(body);
            message.setQos(0);
            client.publish(topic, message);
        }
        log.info("mock mqtt published {} devices in {} ms", count, System.currentTimeMillis() - start);
    }

    /** 下标 0/1/2 为温度、压力、液位。相邻 step 三个值都变。 */
    static double[] point(int index1, int step) {
        double temp = 20 + (index1 % 25) + (step % 8);
        double pressure = Math.round((0.30 + (index1 % 7) * 0.05 + (step % 6) * 0.02) * 100) / 100.0;
        double level = Math.round((0.8 + (index1 % 9) * 0.2 + (step % 5) * 0.1) * 10) / 10.0;
        return new double[]{temp, pressure, level};
    }

    private static void close(MqttClient client) {
        if (client == null) {
            return;
        }
        try {
            if (client.isConnected()) {
                client.disconnect();
            }
            client.close();
        } catch (Exception ignored) {
            // 断线后交给外层重连
        }
    }
}
