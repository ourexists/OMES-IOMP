package com.ourexists.omes.ai.knowledge.service;

import com.ourexists.omes.ai.web.BusinessException;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.encryption.InvalidPasswordException;
import org.apache.pdfbox.text.PDFTextStripper;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * shortcut: 扫描版 PDF 和旧版 .doc 没有文字层，需要时再加 OCR。
 */
public final class KnowledgeFileText {

    public static final int MAX_BYTES = 8 * 1024 * 1024;

    private static final int MAX_XML_BYTES = 2 * 1024 * 1024;
    private static final Charset GB18030 = Charset.forName("GB18030");
    private static final Set<String> TEXT_EXTENSIONS = Set.of("txt", "md", "markdown", "csv", "json");
    private static final Pattern XML_CHAR_REF = Pattern.compile("&#(x?)([0-9a-fA-F]+);");

    private KnowledgeFileText() {
    }

    public static String read(String filename, byte[] bytes) {
        if (bytes == null || bytes.length == 0) {
            throw new BusinessException("请选择文件");
        }
        if (bytes.length > MAX_BYTES) {
            throw new BusinessException("文件不能超过 8MB");
        }
        String extension = extension(filename);
        String text;
        if (TEXT_EXTENSIONS.contains(extension)) {
            text = decodeText(bytes);
        } else if ("docx".equals(extension)) {
            text = readDocx(bytes);
        } else if ("pdf".equals(extension)) {
            text = readPdf(bytes);
        } else {
            throw new BusinessException("只支持 txt、md、csv、json、docx、pdf");
        }
        text = text.replace("\r\n", "\n").replace('\r', '\n').trim();
        if (text.isEmpty()) {
            throw new BusinessException("文件里没有可入库的文字");
        }
        return text;
    }

    public static String titleOf(String filename) {
        String name = filename == null ? "" : filename.replace('\\', '/').trim();
        int slash = name.lastIndexOf('/');
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        int dot = name.lastIndexOf('.');
        if (dot > 0) {
            name = name.substring(0, dot);
        }
        name = name.trim();
        if (name.length() > 80) {
            return name.substring(0, 80);
        }
        return name;
    }

    private static String extension(String filename) {
        String name = filename == null ? "" : filename.trim().toLowerCase(Locale.ROOT);
        int slash = Math.max(name.lastIndexOf('/'), name.lastIndexOf('\\'));
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        int dot = name.lastIndexOf('.');
        if (dot <= 0 || dot == name.length() - 1) {
            return "";
        }
        return name.substring(dot + 1);
    }

    private static String decodeText(byte[] bytes) {
        if (bytes.length >= 3 && (bytes[0] & 0xFF) == 0xEF && (bytes[1] & 0xFF) == 0xBB && (bytes[2] & 0xFF) == 0xBF) {
            return new String(bytes, 3, bytes.length - 3, StandardCharsets.UTF_8);
        }
        if (bytes.length >= 2 && (bytes[0] & 0xFF) == 0xFF && (bytes[1] & 0xFF) == 0xFE) {
            return new String(bytes, StandardCharsets.UTF_16LE);
        }
        if (bytes.length >= 2 && (bytes[0] & 0xFF) == 0xFE && (bytes[1] & 0xFF) == 0xFF) {
            return new String(bytes, StandardCharsets.UTF_16BE);
        }
        CharsetDecoder decoder = StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT);
        try {
            return decoder.decode(ByteBuffer.wrap(bytes)).toString();
        } catch (CharacterCodingException ex) {
            return new String(bytes, GB18030);
        }
    }

    private static String readDocx(byte[] bytes) {
        try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(bytes))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                String name = entry.getName().replace('\\', '/');
                if (name.startsWith("/")) {
                    name = name.substring(1);
                }
                if (!"word/document.xml".equals(name)) {
                    continue;
                }
                byte[] xml = zip.readNBytes(MAX_XML_BYTES + 1);
                if (xml.length > MAX_XML_BYTES) {
                    throw new BusinessException("文档正文过长");
                }
                return docxXmlToText(new String(xml, StandardCharsets.UTF_8));
            }
        } catch (BusinessException ex) {
            throw ex;
        } catch (IOException ex) {
            throw new BusinessException("文件无法读取，请确认是 txt、md 或 docx");
        }
        throw new BusinessException("文件里没有可入库的文字");
    }

    private static String readPdf(byte[] bytes) {
        try (PDDocument document = Loader.loadPDF(bytes)) {
            PDFTextStripper stripper = new PDFTextStripper();
            stripper.setSortByPosition(true);
            return stripper.getText(document);
        } catch (InvalidPasswordException ex) {
            throw new BusinessException("PDF 有密码，无法读取");
        } catch (IOException ex) {
            throw new BusinessException("文件无法读取，请确认是有效的 PDF");
        }
    }

    private static String docxXmlToText(String xml) {
        String text = xml
                .replace("</w:tr>", "\n")
                .replace("</w:p>", "\n")
                .replace("</w:tc>", "\t")
                .replace("<w:tab/>", "\t")
                .replace("<w:tab />", "\t")
                .replace("<w:br/>", "\n")
                .replace("<w:br />", "\n")
                .replaceAll("<[^>]+>", "");
        return unescapeXml(text);
    }

    private static String unescapeXml(String text) {
        Matcher matcher = XML_CHAR_REF.matcher(text);
        StringBuilder out = new StringBuilder();
        while (matcher.find()) {
            String replacement = matcher.group();
            try {
                int radix = matcher.group(1).isEmpty() ? 10 : 16;
                int codePoint = Integer.parseInt(matcher.group(2), radix);
                if (Character.isValidCodePoint(codePoint)) {
                    replacement = new String(Character.toChars(codePoint));
                }
            } catch (NumberFormatException ignored) {
                // keep the original reference
            }
            matcher.appendReplacement(out, Matcher.quoteReplacement(replacement));
        }
        matcher.appendTail(out);
        return out.toString()
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", "\"")
                .replace("&apos;", "'")
                .replace("&amp;", "&");
    }
}
