let mediaRecorder;
let audioChunks = [];
let recording = false;
let audioPlayer = new Audio();

const btn = document.getElementById("btn");
const tableInput = document.getElementById("tableInput");
const langSelect = document.getElementById("langSelect");
const chat = document.getElementById("chat");

const appendMessage = (role, text) => {
  if (!chat || !text) return;
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = `${role}- ${text}`;
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
};

btn.onclick = async () => {
  if (!recording) {
    // STOP AI speech if interrupting
    audioPlayer.pause();
    audioPlayer.currentTime = 0;

    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    mediaRecorder = new MediaRecorder(stream);
    audioChunks = [];

    mediaRecorder.ondataavailable = e => audioChunks.push(e.data);

    mediaRecorder.onstop = async () => {
      const blob = new Blob(audioChunks, { type: "audio/webm" });
      const formData = new FormData();
      formData.append("audio", blob);

      const tableNumber = tableInput?.value?.trim() || "1";
      const selectedLanguage = langSelect?.value || "english";
      formData.append("table_number", tableNumber);
      formData.append("selected_language", selectedLanguage);

      const resp = await fetch("/voice", {
        method: "POST",
        body: formData
      });

      const data = await resp.json();
      if (data.error) {
        appendMessage("ai", data.error);
        return;
      }
      if (data.transcript) {
        appendMessage("user", data.transcript);
      }
      if (data.reply_text) {
        appendMessage("ai", data.reply_text);
      }
      if (data.audio_path) {
        audioPlayer.src = data.audio_path;
        audioPlayer.play();
      }
    };

    mediaRecorder.start();
    recording = true;
    btn.textContent = "🛑 Stop Talking";
    btn.classList.add("recording");

  } else {
    mediaRecorder.stop();
    recording = false;
    btn.textContent = "🎙️ Click to Talk";
    btn.classList.remove("recording");
  }
};
