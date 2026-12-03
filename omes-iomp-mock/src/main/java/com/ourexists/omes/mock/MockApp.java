package com.ourexists.omes.mock;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/** 向本地 EMQX 发布模拟设备报文。档案在 Admin 启动时写入。 */
@SpringBootApplication
public class MockApp {

    public static void main(String[] args) {
        SpringApplication.run(MockApp.class, args);
    }
}
