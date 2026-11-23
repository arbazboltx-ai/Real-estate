"""Teach AI: company prompts, document knowledge base, retrieval, isolation."""
import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from inbox.agent import classify, prompt_for
from inbox.models import AIProfile, KnowledgeChunk, KnowledgeDoc
from inbox.rag import index_document, retrieve

from tests.test_inbox import Base


class PromptTests(Base):
    def test_blank_profile_keeps_default_prompt(self):
        self.assertEqual(prompt_for(self.c1.pk, "BASE", "reply_instructions"), "BASE")

    def test_company_instructions_are_appended(self):
        AIProfile.objects.create(company=self.c1, business_context="We are Alice Lets, open 9 to 5.",
                                 reply_instructions="Never quote prices.")
        text = prompt_for(self.c1.pk, "BASE", "reply_instructions")
        self.assertIn("BASE", text)
        self.assertIn("Alice Lets", text)
        self.assertIn("Never quote prices.", text)
        # another company's profile never leaks in
        self.assertEqual(prompt_for(self.c2.pk, "BASE", "reply_instructions"), "BASE")


class KnowledgeTests(Base):
    def _doc(self, company, title, text):
        doc = KnowledgeDoc.objects.create(
            company=company, title=title,
            file=SimpleUploadedFile(f"{title}.txt", text.encode(), content_type="text/plain"))
        return index_document(doc)

    def test_text_upload_is_chunked_and_keyword_retrieved(self):
        doc = self._doc(self.c1, "Key policy",
                        "Spare keys are collected from the office on Tuesdays between 10 and 12.")
        self.assertGreater(doc.chunk_count, 0)
        self.assertFalse(doc.embedded)  # no AI key in tests
        hits = retrieve(self.c1.pk, "where do I collect spare keys")
        self.assertTrue(hits)
        self.assertIn("Tuesdays", hits[0])

    def test_unrelated_query_returns_nothing(self):
        self._doc(self.c1, "Key policy", "Spare keys are collected from the office on Tuesdays.")
        self.assertEqual(retrieve(self.c1.pk, "boiler warranty"), [])

    def test_other_companys_documents_are_invisible(self):
        self._doc(self.c2, "Secret policy", "The emergency code word is pineapple sundae.")
        self.assertEqual(retrieve(self.c1.pk, "emergency code word pineapple"), [])
        self.assertTrue(retrieve(self.c2.pk, "emergency code word pineapple"))

    def test_docx_text_is_extracted(self):
        from docx import Document
        buf = io.BytesIO()
        d = Document()
        d.add_paragraph("Boiler warranty lasts twelve months from installation.")
        d.save(buf)
        doc = KnowledgeDoc.objects.create(
            company=self.c1, title="Warranty",
            file=SimpleUploadedFile("warranty.docx", buf.getvalue(),
                                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"))
        index_document(doc)
        self.assertIn("twelve months", doc.text)

    def test_embeddings_rank_by_similarity(self):
        doc = self._doc(self.c1, "Mixed", "placeholder text about keys and boilers")
        doc.chunks.all().delete()
        KnowledgeChunk.objects.create(doc=doc, position=0, text="about keys", embedding=[1.0, 0.0])
        KnowledgeChunk.objects.create(doc=doc, position=1, text="about boilers", embedding=[0.0, 1.0])
        with mock.patch("inbox.rag.embed_texts", return_value=[[0.0, 1.0]]):
            hits = retrieve(self.c1.pk, "heating")
        self.assertEqual(hits[0], "about boilers")

    def test_pipeline_sends_instructions_and_knowledge_to_model(self):
        AIProfile.objects.create(company=self.c1, classify_instructions="Treat key requests as repairs.")
        self._doc(self.c1, "Key policy", "Spare keys are collected from the office on Tuesdays.")
        with mock.patch("inbox.agent.llm.chat_json", return_value={
                "category": "repair", "urgency": "normal", "summary": "Wants a spare key"}) as chat:
            classify({"company_id": self.c1.pk, "from_addr": "ann@tenant.example",
                      "subject": "Spare key please", "body": "Can I collect a spare key?"})
        system, user = chat.call_args.args
        self.assertIn("Treat key requests as repairs.", system)
        self.assertIn("Tuesdays", user)


class TeachPageTests(Base):
    def test_save_instructions(self):
        resp = self.client.post(reverse("inbox:teach"), {
            "business_context": "Family run agency.",
            "classify_instructions": "",
            "reply_instructions": "Always offer a callback.",
        })
        self.assertRedirects(resp, reverse("inbox:teach"))
        profile = AIProfile.objects.get(company=self.c1)
        self.assertEqual(profile.reply_instructions, "Always offer a callback.")

    def test_upload_and_reject_bad_type(self):
        ok = self.client.post(reverse("inbox:upload_doc"), {
            "title": "FAQ",
            "file": SimpleUploadedFile("faq.txt", b"Rent is due on the first of each month."),
        })
        self.assertRedirects(ok, reverse("inbox:teach"))
        doc = KnowledgeDoc.objects.get(company=self.c1)
        self.assertIn("first of each month", doc.text)

        bad = self.client.post(reverse("inbox:upload_doc"), {
            "title": "Script",
            "file": SimpleUploadedFile("evil.exe", b"MZ"),
        })
        self.assertRedirects(bad, reverse("inbox:teach"))
        self.assertEqual(KnowledgeDoc.objects.filter(company=self.c1).count(), 1)

    def test_other_company_cannot_delete(self):
        doc = KnowledgeDoc.objects.create(
            company=self.c1, title="Mine",
            file=SimpleUploadedFile("mine.txt", b"private policy text"))
        self.client.force_login(self.bob)
        session = self.client.session
        session["company_id"] = self.c2.pk
        session.save()
        resp = self.client.post(reverse("inbox:delete_doc", args=[doc.pk]))
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(KnowledgeDoc.objects.filter(pk=doc.pk).exists())
