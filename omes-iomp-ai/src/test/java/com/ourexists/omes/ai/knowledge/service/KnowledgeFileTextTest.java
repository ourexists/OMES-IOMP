package com.ourexists.omes.ai.knowledge.service;

import com.ourexists.omes.ai.web.BusinessException;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.PDPageContentStream;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import org.apache.pdfbox.pdmodel.font.Standard14Fonts;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayOutputStream;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class KnowledgeFileTextTest {

    @Test
    void readsUtf8AndGbkText() {
        assertEquals("点检标准", KnowledgeFileText.read("guide.txt", "点检标准".getBytes(StandardCharsets.UTF_8)));
        byte[] gbk = "检查油位".getBytes(Charset.forName("GB18030"));
        assertEquals("检查油位", KnowledgeFileText.read("guide.txt", gbk));
    }

    @Test
    void readsDocxParagraphs() throws Exception {
        String xml = "<w:document><w:p><w:r><w:t>点检</w:t></w:r><w:r><w:t> A&amp;B</w:t></w:r></w:p>"
                + "<w:p><w:r><w:t>油位</w:t></w:r></w:p></w:document>";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(out)) {
            zip.putNextEntry(new ZipEntry("word/document.xml"));
            zip.write(xml.getBytes(StandardCharsets.UTF_8));
            zip.closeEntry();
        }
        String text = KnowledgeFileText.read("作业指导.docx", out.toByteArray());
        assertTrue(text.contains("点检 A&B"));
        assertTrue(text.contains("油位"));
        assertEquals("作业指导", KnowledgeFileText.titleOf("作业指导.docx"));
    }

    @Test
    void readsPdfText() throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (PDDocument doc = new PDDocument()) {
            PDPage page = new PDPage();
            doc.addPage(page);
            try (PDPageContentStream content = new PDPageContentStream(doc, page)) {
                content.beginText();
                content.setFont(new PDType1Font(Standard14Fonts.FontName.HELVETICA), 12);
                content.newLineAtOffset(50, 700);
                content.showText("Check oil level");
                content.endText();
            }
            doc.save(out);
        }
        assertEquals("Check oil level", KnowledgeFileText.read("guide.pdf", out.toByteArray()));
    }

    @Test
    void rejectsOldDoc() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> KnowledgeFileText.read("scan.doc", new byte[]{1, 2, 3}));
        assertEquals("只支持 txt、md、csv、json、docx、pdf", ex.getMessage());
    }
}
