# IDEA Docker：对本文件右键 Run；Build context = 仓库根目录
# 运行前先 mvn package。容器内经 host.docker.internal 连宿主机 EMQX（默认 1883）

FROM eclipse-temurin:21-jre-jammy

WORKDIR /app

COPY omes-iomp-mock/target/omes-iomp-mock-*.jar /app/app.jar

ENV JAVA_OPTS="-Xms128m -Xmx256m" \
    TZ=Asia/Shanghai \
    OMES_MOCK_BROKER=tcp://host.docker.internal:1883 \
    OMES_MOCK_TOPIC=omes/mock/equip \
    OMES_MOCK_COUNT=40000 \
    OMES_MOCK_PERIOD_SECONDS=10

ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -Duser.timezone=GMT+08 -jar /app/app.jar"]
