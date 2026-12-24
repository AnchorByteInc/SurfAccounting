<template>
  <section class="space-y-4">
    <!-- The API's own sentence: why a file was refused, or that it was filed or
         deleted. It sits above the list so it is the first thing read after the
         action that produced it. -->
    <p
      v-if="feedback"
      role="alert"
      class="rounded-lg p-4 text-sm font-bold"
      :class="
        feedback.tone === 'error'
          ? 'bg-error/10 text-error'
          : 'bg-primary/10 text-primary'
      "
    >
      {{ feedback.message }}
    </p>

    <!-- A document that does not exist yet cannot hold a file, so the panel says
         so rather than offering an upload the API would refuse. -->
    <p v-if="!documentId" class="card text-sm text-muted">
      Save this {{ kind }} first. Supporting documents can be filed once it has
      been created — and they can still be filed after it is posted, because
      they are the evidence for it rather than a change to it.
    </p>

    <TableCard v-else>
      <template #header>
        <h3 class="text-lg font-bold text-on-surface">Supporting documents</h3>
        <p class="mt-1 text-sm text-muted">
          A receipt, a signed delivery note or the contract behind this
          {{ kind }}. Filing one is not an edit, so a posted {{ kind }} still
          takes them.
        </p>
      </template>

      <table class="standard-table">
        <thead>
          <tr>
            <th>File</th>
            <th>Size</th>
            <th>Filed by</th>
            <th>Filed on</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="attachment in attachments" :key="attachment.id">
            <td class="font-medium">
              <button
                type="button"
                class="text-left text-primary hover:underline"
                :title="`Download ${attachment.filename}`"
                @click="download(attachment)"
              >
                {{ attachment.filename }}
              </button>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ humanSize(attachment.size) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ attachment.created_by || "—" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ filedOn(attachment.created_at) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <button
                type="button"
                class="rounded-full p-2 text-error hover:bg-primary/8"
                :title="`Delete ${attachment.filename}`"
                :disabled="deletingId === attachment.id"
                @click="remove(attachment)"
              >
                <span class="material-icons text-[20px]">delete</span>
              </button>
            </td>
          </tr>
          <tr v-if="attachments.length === 0">
            <td colspan="5" class="px-6 py-10 text-center text-muted">
              {{
                isLoading ? "Loading documents..." : "No documents filed yet."
              }}
            </td>
          </tr>
        </tbody>
      </table>

      <template #footer>
        <div
          class="flex flex-col gap-3 border-t border-divider p-6 sm:flex-row sm:items-center"
        >
          <input
            ref="fileInput"
            type="file"
            :accept="ACCEPTED_TYPES"
            class="form-input sm:max-w-sm"
            :disabled="isUploading"
            @change="onFileChange"
          />
          <button
            type="button"
            class="btn-primary"
            :disabled="!selectedFile || isUploading"
            @click="upload"
          >
            <span class="material-icons">upload</span>
            {{ isUploading ? "Uploading..." : "Upload" }}
          </button>
          <p class="text-xs text-muted sm:ml-auto">
            PDF, image, CSV, spreadsheet, Word or ZIP, up to 10 MB.
          </p>
        </div>
      </template>
    </TableCard>
  </section>
</template>

<script setup>
import { ref, watch } from "vue";
import attachmentService from "../services/attachmentService";
import TableCard from "./TableCard.vue";
import { apiErrorMessage, blobErrorMessage } from "../utils/apiErrors";
import { filenameFromDisposition, saveBlob } from "../utils/download";

const props = defineProps({
  //: The document the files are filed against. Both documents use the same
  //: endpoints, so the panel only has to know which one it is looking at.
  kind: {
    type: String,
    required: true,
    validator: (value) => ["invoice", "bill"].includes(value),
  },
  //: The saved document's id. A form that has not been saved yet has none, and
  //: then there is nothing to file a document against.
  documentId: { type: [Number, String], default: null },
});

//: The kinds the API accepts, and the size cap it enforces (10 MB, 413 above it).
const ACCEPTED_TYPES = ".pdf,.png,.jpg,.jpeg,.gif,.csv,.txt,.xlsx,.docx,.zip";

const attachments = ref([]);
const isLoading = ref(false);
const isUploading = ref(false);
const deletingId = ref(null);
const selectedFile = ref(null);
const fileInput = ref(null);
//: `{ tone: "success" | "error", message }`, or `null` when there is nothing to
//: say. Both tones are the API's own wording.
const feedback = ref(null);

const setFeedback = (tone, message) => {
  feedback.value = message ? { tone, message } : null;
};

// What the API lists is what is shown: the panel keeps no copy of its own, so a
// refresh after an upload or a delete is the only way the list changes.
const fetchAttachments = async () => {
  if (!props.documentId) {
    attachments.value = [];
    return;
  }

  isLoading.value = true;
  try {
    const response = await attachmentService.getAttachments(
      props.kind,
      props.documentId,
    );
    attachments.value = response.data?.attachments || [];
  } catch (error) {
    console.error("Failed to fetch the supporting documents:", error);
    setFeedback(
      "error",
      apiErrorMessage(error, "Failed to load the supporting documents."),
    );
  } finally {
    isLoading.value = false;
  }
};

// A new document id means a different document's files.
watch(() => props.documentId, fetchAttachments, { immediate: true });

const onFileChange = (event) => {
  selectedFile.value = event.target.files?.[0] || null;
  // Choosing another file is the answer to a refusal, so the refusal goes.
  if (selectedFile.value) setFeedback(null, "");
};

const upload = async () => {
  if (!selectedFile.value || !props.documentId || isUploading.value) return;

  isUploading.value = true;
  setFeedback(null, "");
  try {
    const response = await attachmentService.uploadAttachment(
      props.kind,
      props.documentId,
      selectedFile.value,
    );
    setFeedback(
      "success",
      `Filed ${response.data?.filename || selectedFile.value.name}.`,
    );
    selectedFile.value = null;
    // Reset so picking the same file again still fires a change event.
    if (fileInput.value) fileInput.value.value = "";
    await fetchAttachments();
  } catch (error) {
    // The API explains a refused type, an empty file and the size cap in one
    // sentence, and that sentence is what the person needs in order to correct
    // it.
    console.error("Failed to file the document:", error);
    setFeedback(
      "error",
      apiErrorMessage(error, "Failed to file the document."),
    );
  } finally {
    isUploading.value = false;
  }
};

const download = async (attachment) => {
  try {
    const response = await attachmentService.downloadAttachment(attachment.id);
    saveBlob(
      response.data,
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
        attachment.filename,
    );
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to
    // be read back out of it.
    console.error("Failed to download the document:", error);
    setFeedback(
      "error",
      await blobErrorMessage(error, "The document could not be downloaded."),
    );
  }
};

const remove = async (attachment) => {
  const confirmed = confirm(
    `Delete "${attachment.filename}"? The file is removed from this ${props.kind} for good.`,
  );
  if (!confirmed) return;

  deletingId.value = attachment.id;
  setFeedback(null, "");
  try {
    const response = await attachmentService.deleteAttachment(attachment.id);
    setFeedback("success", response.data?.message || "Attachment deleted.");
    await fetchAttachments();
  } catch (error) {
    console.error("Failed to delete the document:", error);
    setFeedback(
      "error",
      apiErrorMessage(error, "Failed to delete the document."),
    );
  } finally {
    deletingId.value = null;
  }
};

//: A size a person can read: the API reports bytes, and 20480 is not a size.
const humanSize = (bytes) => {
  const size = Number(bytes);
  if (!Number.isFinite(size) || size < 0) return "—";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
};

//: The API sends `2026-03-19T10:00:00`; the column shows the same figures in one
//: readable stamp rather than a locale-dependent one.
const filedOn = (createdAt) =>
  createdAt ? String(createdAt).replace("T", " ").slice(0, 16) : "—";
</script>
