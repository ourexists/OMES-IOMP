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
 * 温度、压力、液位按设备和轮次拉开。每小时随机 5 到 10 台抬高温度报警，小时内不换，下一小时再抽一批。
 * 约 0.25% 停报直到被判离线。
 */
@Component
public class MockMqttPublisher implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(MockMqttPublisher.class);
    private static final ZoneOffset ZONE = ZoneOffset.ofHours(8);
    /** 长于默认离线超时（120 秒），停报约 5 分钟后恢复。 */
    static final int OFFLINE_HOLD_SECONDS = 300;
    /** 同一批报警保持一小时，到点整批换掉。 */
    static final int ALARM_HOLD_SECONDS = 3600;
    private static final int ALARM_MIN = 5;
    private static final int ALARM_MAX = 10;
    private static final int OFFLINE_EVERY = 400;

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
        int step = round / Math.max(periodSeconds, 1);
        String time = OffsetDateTime.now(ZONE).toString();
        int published = 0;
        for (int i = 1; i <= count; i++) {
            double[] point = sample(i, step, periodSeconds, count);
            if (point == null) {
                continue;
            }
            int run = i % 10 == 0 ? 0 : 1;
            byte[] body = MockEquipPayload.json(
                    MockEquipContract.deviceCode(i), time, run, point[0], point[1], point[2])
                    .getBytes(StandardCharsets.UTF_8);
            MqttMessage message = new MqttMessage(body);
            message.setQos(0);
            client.publish(topic, message);
            published++;
        }
        log.info("mock mqtt published {}/{} devices in {} ms",
                published, count, System.currentTimeMillis() - start);
    }

    /** 停报返回 null。报警时温度抬到规则阈值以上，其余读数仍按设备区分。 */
    static double[] sample(int index1, int step, int periodSeconds, int deviceCount) {
        if (offline(index1, step, holdSteps(periodSeconds, OFFLINE_HOLD_SECONDS))) {
            return null;
        }
        double[] point = point(index1, step);
        if (alarming(index1, step, holdSteps(periodSeconds, ALARM_HOLD_SECONDS), deviceCount)) {
            point[0] = MockEquipContract.ALARM_TEMP;
        }
        return point;
    }

    static int holdSteps(int periodSeconds, int holdSeconds) {
        int period = Math.max(periodSeconds, 1);
        return Math.max(1, (holdSeconds + period - 1) / period);
    }

    /** 当前小时抽中的设备。同一小时内结果不变。 */
    static boolean alarming(int index1, int step, int holdSteps, int deviceCount) {
        if (index1 < 1 || index1 > deviceCount) {
            return false;
        }
        int hour = step / Math.max(holdSteps, 1);
        int quota = Math.min(alarmQuota(hour), deviceCount);
        int stride = coprimeStride(hour, deviceCount);
        int start = Math.floorMod(mix(hour + 1, 13), deviceCount);
        for (int slot = 0; slot < quota; slot++) {
            int id = (int) (Math.floorMod(start + (long) slot * stride, deviceCount) + 1);
            if (id == index1) {
                return true;
            }
        }
        return false;
    }

    private static int alarmQuota(int hour) {
        return ALARM_MIN + Math.floorMod(mix(hour + 1, 97), ALARM_MAX - ALARM_MIN + 1);
    }

    /** 与设备总数互质，保证这一小时抽出的下标不重复。 */
    private static int coprimeStride(int hour, int count) {
        if (count <= 1) {
            return 1;
        }
        int stride = 1 + Math.floorMod(mix(hour + 1, 29), count - 1);
        while (gcd(stride, count) != 1) {
            stride = stride == count - 1 ? 1 : stride + 1;
        }
        return stride;
    }

    private static int gcd(int a, int b) {
        while (b != 0) {
            int t = a % b;
            a = b;
            b = t;
        }
        return a;
    }

    static boolean offline(int index1, int step, int holdSteps) {
        int window = step / Math.max(holdSteps, 1);
        return Math.floorMod(index1 * 3 + window, OFFLINE_EVERY) == 0;
    }

    /** 下标 0/1/2 为温度、压力、液位。相邻设备和相邻 step 三个值都变，正常温度低于报警阈值。 */
    static double[] point(int index1, int step) {
        int tempMix = mix(index1, 11);
        int pressureMix = mix(index1, 23);
        int levelMix = mix(index1, 47);
        double temp = Math.round((15 + (tempMix % 500) * 0.1 + (step % 8) * 0.3) * 10) / 10.0;
        double pressure = Math.round((0.12 + (pressureMix % 100) * 0.008 + (step % 6) * 0.015) * 100) / 100.0;
        double level = Math.round((0.3 + (levelMix % 50) * 0.1 + (step % 5) * 0.1) * 10) / 10.0;
        return new double[]{temp, pressure, level};
    }

    private static int mix(int index1, int salt) {
        int mixed = index1 * salt;
        mixed ^= mixed >>> 16;
        return mixed & 0x7fffffff;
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
