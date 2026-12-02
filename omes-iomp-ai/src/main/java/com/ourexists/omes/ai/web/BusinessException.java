package com.ourexists.omes.ai.web;

public class BusinessException extends RuntimeException {

    private final int code;

    public BusinessException(String msg) {
        this(500, msg);
    }

    public BusinessException(int code, String msg) {
        super(msg);
        this.code = code;
    }

    public int getCode() {
        return code;
    }
}
