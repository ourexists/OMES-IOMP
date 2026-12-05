# IDEA Docker：对本文件右键 Run；Build context = 仓库根目录
# 运行前先 mvn package。嵌入式 Flink 1.20.1 需要 JDK 17（JRE 没有 jdk.compiler，--add-exports 会启动失败）
# 本地 Dashboard 监听容器 8081。直接 docker run 时连宿主机已映射的 RabbitMQ；Compose 会把 RABBITMQ_HOST 改成服务名 rabbitmq

FROM eclipse-temurin:17-jdk-jammy

WORKDIR /app

COPY omes-iomp-flinker/omes-iomp-flinker-workshop-boot/target/omes-iomp-flinker-workshop-boot-*.jar /app/app.jar

ENV JAVA_TOOL_OPTIONS="-Xms256m -Xmx1024m" \
    TZ=Asia/Shanghai \
    RABBITMQ_HOST=host.docker.internal \
    RABBITMQ_PORT=5672 \
    RABBITMQ_USERNAME=admin \
    RABBITMQ_PASSWORD=TyY6Df3bZe \
    RABBITMQ_VHOST=/

EXPOSE 8081

ENTRYPOINT ["java", \
    "--add-exports=java.base/sun.net.util=ALL-UNNAMED", \
    "--add-exports=java.rmi/sun.rmi.registry=ALL-UNNAMED", \
    "--add-exports=jdk.compiler/com.sun.tools.javac.api=ALL-UNNAMED", \
    "--add-exports=jdk.compiler/com.sun.tools.javac.file=ALL-UNNAMED", \
    "--add-exports=jdk.compiler/com.sun.tools.javac.parser=ALL-UNNAMED", \
    "--add-exports=jdk.compiler/com.sun.tools.javac.tree=ALL-UNNAMED", \
    "--add-exports=jdk.compiler/com.sun.tools.javac.util=ALL-UNNAMED", \
    "--add-exports=java.security.jgss/sun.security.krb5=ALL-UNNAMED", \
    "--add-opens=java.base/java.lang=ALL-UNNAMED", \
    "--add-opens=java.base/java.net=ALL-UNNAMED", \
    "--add-opens=java.base/java.io=ALL-UNNAMED", \
    "--add-opens=java.base/java.nio=ALL-UNNAMED", \
    "--add-opens=java.base/sun.nio.ch=ALL-UNNAMED", \
    "--add-opens=java.base/java.lang.reflect=ALL-UNNAMED", \
    "--add-opens=java.base/java.text=ALL-UNNAMED", \
    "--add-opens=java.base/java.time=ALL-UNNAMED", \
    "--add-opens=java.base/java.util=ALL-UNNAMED", \
    "--add-opens=java.base/java.util.concurrent=ALL-UNNAMED", \
    "--add-opens=java.base/java.util.concurrent.atomic=ALL-UNNAMED", \
    "--add-opens=java.base/java.util.concurrent.locks=ALL-UNNAMED", \
    "-Duser.timezone=GMT+08", \
    "-jar", "/app/app.jar"]
