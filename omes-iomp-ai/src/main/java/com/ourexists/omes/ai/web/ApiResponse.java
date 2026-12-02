package com.ourexists.omes.ai.web;

import lombok.Data;

/**
 * 与原 era {@code JsonResponseEntity} 相同的 JSON 字段，供前端继续按 code/msg/data 解析。
 */
@Data
public class ApiResponse<T> {

    private int code;
    private String msg;
    private T data;

    public static <K> ApiResponse<K> success(K data) {
        ApiResponse<K> response = new ApiResponse<>();
        response.code = 200;
        response.msg = "操作成功";
        response.data = data;
        return response;
    }

    public static ApiResponse<Void> fail(int code, String msg) {
        ApiResponse<Void> response = new ApiResponse<>();
        response.code = code;
        response.msg = msg;
        return response;
    }
}
