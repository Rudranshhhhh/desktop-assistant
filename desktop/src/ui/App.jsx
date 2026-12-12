import React, { useEffect, useRef, useState } from "react";
import { Activity, Archive, Brain, CalendarDays, Command, Download, History, Mic, Settings, Shield, Sparkles, Wrench, Trash2, Pencil, Square, Volume2 } from "lucide-react";
import { shouldStartRecording } from "./voice-utils.js";

const nav = [
  ["Overview", Activity],
  ["Chat", Sparkles],
  ["Memory", Brain],
  ["Schedule", CalendarDays],
  ["Skills", Wrench],
  ["Activity", History],
  ["Settings", Settings],
];
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function getSystemTimezone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

function localDateInTimezone(timezone) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function dateInTimezone(value, timezone) {
  if (!value) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date(value));
  const values = Object.fromEntries(parts.map(({ type, value: part }) => [type, part]));
  return `${values.year}-${values.month}-${values.day}`;
}

function dateTimeLocalValue(value) {
  const date = new Date(value);
  const pad = (part) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function SectionHeading({ title, description, action }) {
  return <section className="section-heading"><div><h3>{title}</h3><p>{description}</p></div>{action}</section>;
}

export default function App() {
  const [backend, setBackend] = useState("Checking...");
  const [resourceStates, setResourceStates] = useState({});
  const [activePage, setActivePage] = useState("Overview");
  const [assistantState, setAssistantState] = useState("IDLE");
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [activity, setActivity] = useState([]);
  const [confirmation, setConfirmation] = useState(null);
  const [approvalQueue, setApprovalQueue] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [memories, setMemories] = useState([]);
  const [memoryDashboard, setMemoryDashboard] = useState(null);
  const [pendingMemories, setPendingMemories] = useState([]);
  const [pendingDrafts, setPendingDrafts] = useState({});
  const [memoryHistory, setMemoryHistory] = useState(null);
  const [showArchivedMemories, setShowArchivedMemories] = useState(false);
  const [memoryCategory, setMemoryCategory] = useState("");
  const [tasks, setTasks] = useState([]);
  const [allTasks, setAllTasks] = useState([]);
  const [projects, setProjects] = useState([]);
  const [projectSummaries, setProjectSummaries] = useState([]);
  const [projectSummaryError, setProjectSummaryError] = useState("");
  const [events, setEvents] = useState([]);
  const [eventTitle, setEventTitle] = useState("");
  const [eventStart, setEventStart] = useState("");
  const [eventEnd, setEventEnd] = useState("");
  const [eventType, setEventType] = useState("event");
  const [eventLocation, setEventLocation] = useState("");
  const [editingEvent, setEditingEvent] = useState(null);
  const [availability, setAvailability] = useState(null);
  const [availabilityError, setAvailabilityError] = useState("");
  const [plan, setPlan] = useState(null);
  const [planError, setPlanError] = useState("");
  const [planningBusy, setPlanningBusy] = useState(false);
  const [reminders, setReminders] = useState([]);
  const [reminderStatus, setReminderStatus] = useState(null);
  const [remindersEnabled, setRemindersEnabled] = useState(true);
  const [reminderTitle, setReminderTitle] = useState("");
  const [reminderBody, setReminderBody] = useState("");
  const [reminderDue, setReminderDue] = useState("");
  const [reminderRecurrence, setReminderRecurrence] = useState("");
  const [reminderError, setReminderError] = useState("");
  const [schedulePreferences, setSchedulePreferences] = useState(() => ({
    timezone: getSystemTimezone(),
    working_days: null,
    work_start: null,
    work_end: null,
    default_planning_start: "09:00",
    default_planning_end: "21:00",
    buffer_before_minutes: 0,
    buffer_after_minutes: 0,
    task_buffer_minutes: 10,
    planning_daily_limit_minutes: 240,
    breaks: [],
  }));
  const [scheduleSaved, setScheduleSaved] = useState(false);
  const [timetables, setTimetables] = useState([]);
  const [timetableDrafts, setTimetableDrafts] = useState({});
  const [taskTitle, setTaskTitle] = useState("");
  const [taskDue, setTaskDue] = useState("");
  const [taskDuration, setTaskDuration] = useState("");
  const [taskActualDuration, setTaskActualDuration] = useState("");
  const [taskPriority, setTaskPriority] = useState(3);
  const [taskStatus, setTaskStatus] = useState("not_started");
  const [taskCategory, setTaskCategory] = useState("general");
  const [taskProjectId, setTaskProjectId] = useState("");
  const [editingTask, setEditingTask] = useState(null);
  const [projectName, setProjectName] = useState("");
  const [scheduleError, setScheduleError] = useState("");
  const [skills, setSkills] = useState([]);
  const [settings, setSettings] = useState(null);
  const [memoryQuery, setMemoryQuery] = useState("");
  const [editingMemory, setEditingMemory] = useState(null);
  const [settingsSaved, setSettingsSaved] = useState(false);
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [approvalRemaining, setApprovalRemaining] = useState(null);
  const [recording, setRecording] = useState(false);
  const [recordingElapsed, setRecordingElapsed] = useState(0);
  const [voiceError, setVoiceError] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const voiceSessionRef = useRef(null);
  const cancelledRecordingRef = useRef(false);
  const recordingStartedRef = useRef(0);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);
  const playbackRef = useRef(null);
  const initializationTokenRef = useRef(0);
  const initializingRef = useRef(false);
  const pushToTalkActiveRef = useRef(false);
  const confirmationVoiceRef = useRef(false);

  const loadResource = (key, request, apply, errorMessage, onError = null) => {
    setResourceStates((current) => ({
      ...current,
      [key]: { status: "loading", error: "" },
    }));
    return Promise.resolve()
      .then(request)
      .then(async (value) => {
        if (value === undefined) throw new Error("No response");
        await apply(value);
        setResourceStates((current) => ({
          ...current,
          [key]: { status: "ready", error: "" },
        }));
      })
      .catch(() => {
        setResourceStates((current) => ({
          ...current,
          [key]: { status: "error", error: errorMessage },
        }));
        onError?.();
      });
  };
  const refresh = () => {
    loadResource("conversations", () => window.jarvis?.conversations(), setConversations, "Conversation history could not be loaded.");
    loadResource("memories", () => window.jarvis?.memories(showArchivedMemories), setMemories, "Memories could not be loaded.");
    loadResource("memoryDashboard", () => window.jarvis?.memoryDashboard(), setMemoryDashboard, "Memory summaries could not be loaded.");
    loadResource("pendingMemories", () => window.jarvis?.pendingMemories(), setPendingMemories, "Pending memory suggestions could not be loaded.");
    loadResource(
      "tasks",
      async () => Promise.all([window.jarvis?.prioritizedTasks(), window.jarvis?.tasks()]),
      ([prioritized, all]) => {
        if (prioritized === undefined || all === undefined) throw new Error("No task response");
        setTasks(prioritized);
        setAllTasks(all);
      },
      "Tasks could not be loaded.",
    );
    loadResource("projects", () => window.jarvis?.projects(), async (items) => {
      setProjects(items);
      await loadResource(
        "projectSummaries",
        () => Promise.all(items.map((item) => window.jarvis?.projectSummary(item.id))),
        (summaries) => {
          setProjectSummaries(summaries.filter(Boolean));
          setProjectSummaryError("");
        },
        "Project summaries could not be loaded.",
        () => setProjectSummaryError("Project summaries could not be loaded. Check the JARVIS connection and retry."),
      );
    }, "Projects could not be loaded.", () => setProjectSummaryError("Projects could not be loaded. Check the JARVIS connection and retry."));
    loadResource("events", () => window.jarvis?.events(), setEvents, "Events could not be loaded.");
    const timezone = getSystemTimezone();
    loadResource("schedulePreferences", () => window.jarvis?.schedulePreferences(), (saved) => {
      if (saved) {
        setSchedulePreferences(saved);
      }
      else setSchedulePreferences((current) => ({ ...current, timezone }));
    }, "Availability preferences could not be loaded.");
    loadResource(
      "availability",
      () => window.jarvis?.availability(localDateInTimezone(timezone), timezone),
      (result) => { setAvailability(result); setAvailabilityError(""); },
      "Availability could not be calculated.",
      () => setAvailabilityError("Availability could not be calculated. Check the JARVIS connection and retry."),
    );
    loadResource("plan", () => window.jarvis?.planForDate("day", localDateInTimezone(timezone)), (saved) => {
      if (saved) setPlan((current) => current || saved);
    }, "The saved plan could not be loaded.");
    loadResource("reminders", () => window.jarvis?.reminders(), setReminders, "Reminders could not be loaded.");
    loadResource("reminderStatus", () => window.jarvis?.reminderStatus(), setReminderStatus, "Reminder status could not be loaded.");
    loadResource("reminderSettings", () => window.jarvis?.reminderSettings(), (result) => setRemindersEnabled(result.enabled), "Reminder settings could not be loaded.");
    loadResource("timetables", () => window.jarvis?.timetables(), setTimetables, "Timetables could not be loaded.");
    loadResource("activity", () => window.jarvis?.activity(), (items) => setActivity(items.map((item) => ({
      tool: item.tool, call_id: item.call_id, result: JSON.parse(item.result), timestamp: item.created_at,
    }))), "Activity could not be loaded.");
    loadResource("skills", () => window.jarvis?.skills(), setSkills, "Skills could not be loaded.");
    loadResource("settings", () => window.jarvis?.settings(), setSettings, "Settings could not be loaded.");
  };
  const runSafely = async (operation, fallback = "The request failed.") => {
    try {
      return await operation();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : fallback);
      return null;
    }
  };

  useEffect(() => {
    window.jarvis?.backendHealth()
      .then((result) => setBackend(result.status === "ok" ? "Connected" : "Offline"))
      .catch(() => setBackend("Offline"));
    refresh();
    const timer = setInterval(() => {
      window.jarvis?.assistantState().then((result) => setAssistantState(result.state)).catch(() => {});
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const unsubscribe = window.jarvis?.onPushToTalk?.(({ active }) => {
      pushToTalkActiveRef.current = active;
      if (active) void startRecording();
      else void stopRecording();
    });
    return () => unsubscribe?.();
  }, [recording, sending, speaking, settings, messages, conversationId]);

  useEffect(() => {
    if (!recording) {
      setRecordingElapsed(0);
      return undefined;
    }
    const timer = setInterval(() => {
      const elapsed = Math.floor((Date.now() - recordingStartedRef.current) / 1000);
      setRecordingElapsed(elapsed);
      const maximum = settings?.voice?.max_recording_seconds || 60;
      if (elapsed >= maximum) stopRecording();
    }, 250);
    return () => clearInterval(timer);
  }, [recording, settings]);

  useEffect(() => {
    if (!confirmation?.expires_at) {
      setApprovalRemaining(null);
      return undefined;
    }
    let expiredNotified = false;
    const update = () => {
      const remaining = Math.max(0, Math.ceil((Date.parse(confirmation.expires_at) - Date.now()) / 1000));
      setApprovalRemaining(remaining);
      if (remaining === 0 && !expiredNotified) {
        expiredNotified = true;
        setConfirmation(null);
        if (confirmationVoiceRef.current) {
          void speakResponse("The approval request expired. Nothing was executed.");
        }
        confirmationVoiceRef.current = false;
      }
    };
    update();
    const timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }, [confirmation]);

  const loadConversation = async (id) => {
    const loaded = await window.jarvis?.conversation(id);
    if (!loaded) return;
    setConversationId(loaded.id);
    setMessages(loaded.messages.filter((item) => item.role !== "tool").map((item) => ({ role: item.role, content: item.content })));
    setActivePage("Chat");
  };

  const sendMessage = async (event) => {
    event.preventDefault();
    const content = message.trim();
    if (!content || sending) return;
    const nextMessages = [...messages, { role: "user", content }];
    setMessages(nextMessages);
    setMessage("");
    setError("");
    setSending(true);
    try {
      const result = await window.jarvis?.chat(nextMessages, conversationId) ?? { error: "Desktop bridge unavailable." };
      if (result.error) throw new Error(result.error);
      const assistantMessage = result.memory_warning
        ? `${result.message}\n\n${result.memory_warning}`
        : result.message;
      setMessages([...nextMessages, { role: "assistant", content: assistantMessage }]);
      const pendingApprovals = result.pending_approvals?.length
        ? result.pending_approvals
        : result.confirmation_required ? [result.confirmation_required] : [];
      setConfirmation(pendingApprovals[0] || null);
      setApprovalQueue(pendingApprovals.slice(1));
      if (result.conversation_id) {
        setConversationId(result.conversation_id);
      }
      if (result.conversation_id || result.events?.length || result.memory_updates?.length || result.task_updates?.length) refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to send message.");
    } finally {
      setSending(false);
    }
  };

  const approveVoiceOrTextAction = async () => {
    if (!confirmation || approvalBusy) return;
    setApprovalBusy(true);
    try {
      const result = await window.jarvis?.resolveApproval(confirmation.id, true);
      if (result?.error) throw new Error(result.error);
      setMessages((current) => [...current, { role: "assistant", content: result.message }]);
      setConfirmation(approvalQueue[0] || null);
      setApprovalQueue((current) => current.slice(1));
      refresh();
      if (confirmationVoiceRef.current && approvalQueue.length === 0) {
        await speakResponse(result.message);
      }
      if (approvalQueue.length === 0) confirmationVoiceRef.current = false;
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to approve the action.");
    } finally {
      setApprovalBusy(false);
    }
  };

  const rejectVoiceOrTextAction = async () => {
    if (!confirmation || approvalBusy) return;
    setApprovalBusy(true);
    try {
      const result = await window.jarvis?.resolveApproval(confirmation.id, false);
      if (result?.error) throw new Error(result.error);
      setConfirmation(approvalQueue[0] || null);
      setApprovalQueue((current) => current.slice(1));
      if (confirmationVoiceRef.current && approvalQueue.length === 0) {
        await speakResponse("The requested action was rejected. Nothing was executed.");
      }
      if (approvalQueue.length === 0) confirmationVoiceRef.current = false;
      refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to reject the action.");
    } finally {
      setApprovalBusy(false);
    }
  };

  const stopSpeaking = () => {
    audioRef.current?.pause();
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    if (playbackRef.current) {
      window.jarvis?.cancelPlayback(playbackRef.current).catch(() => {});
    }
    audioRef.current = null;
    audioUrlRef.current = null;
    playbackRef.current = null;
    setSpeaking(false);
  };

  const speakResponse = async (text) => {
    if (!settings?.voice?.output_enabled) return;
    stopSpeaking();
    setSpeaking(true);
    try {
      const result = await window.jarvis?.speak(text);
      if (!result?.audio_base64) throw new Error("Voice output returned no audio.");
      const bytes = Uint8Array.from(atob(result.audio_base64), (character) => character.charCodeAt(0));
      const playback = await window.jarvis?.startPlayback();
      if (!playback?.playback_id) throw new Error("Unable to start voice playback.");
      const url = URL.createObjectURL(new Blob([bytes], { type: result.content_type }));
      const audio = new Audio(url);
      playbackRef.current = playback.playback_id;
      audioUrlRef.current = url;
      audioRef.current = audio;
      audio.onended = async () => {
        await window.jarvis?.completePlayback(playback.playback_id).catch(() => {});
        URL.revokeObjectURL(url);
        playbackRef.current = null;
        audioUrlRef.current = null;
        setSpeaking(false);
      };
      await audio.play();
    } catch (requestError) {
      if (playbackRef.current) await window.jarvis?.cancelPlayback(playbackRef.current).catch(() => {});
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      playbackRef.current = null;
      audioUrlRef.current = null;
      setVoiceError(requestError instanceof Error ? requestError.message : "Unable to play voice output.");
      setSpeaking(false);
    }
  };

  const startRecording = async () => {
    if (!shouldStartRecording({
      recording,
      sending,
      speaking,
      initializationActive: initializingRef.current,
      inputEnabled: !settings?.voice || Boolean(settings.voice.input_enabled),
    })) return;
    const token = ++initializationTokenRef.current;
    initializingRef.current = true;
    pushToTalkActiveRef.current = true;
    setVoiceError("");
    cancelledRecordingRef.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: settings?.voice?.microphone_id ? { deviceId: { exact: settings.voice.microphone_id } } : true,
      });
      if (token !== initializationTokenRef.current || !pushToTalkActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        initializingRef.current = false;
        setRecording(false);
        return;
      }
      const session = await window.jarvis?.voiceSession();
      if (token !== initializationTokenRef.current || !pushToTalkActiveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        if (session?.session_id) await window.jarvis?.cancelVoiceSession(session.session_id).catch(() => {});
        initializingRef.current = false;
        setRecording(false);
        return;
      }
      if (!session?.session_id) throw new Error(session?.error || "Unable to start a voice session.");
      const recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        const cancelled = cancelledRecordingRef.current;
        cancelledRecordingRef.current = false;
        if (cancelled) return;
        try {
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const bytes = new Uint8Array(await blob.arrayBuffer());
          const result = await window.jarvis?.voiceChat(bytes, blob.type, conversationId, session.session_id);
          if (result?.error) throw new Error(result.error);
          const nextMessages = [...messages, { role: "user", content: result.transcription }];
          setMessages([...nextMessages, { role: "assistant", content: result.message }]);
          const pendingApprovals = result.pending_approvals?.length
            ? result.pending_approvals
            : result.confirmation_required ? [result.confirmation_required] : [];
          confirmationVoiceRef.current = pendingApprovals.length > 0;
          setConfirmation(pendingApprovals[0] || null);
          setApprovalQueue(pendingApprovals.slice(1));
          if (result.conversation_id) {
            setConversationId(result.conversation_id);
            refresh();
          }
          if (!result.confirmation_required) await speakResponse(result.message);
        } catch (requestError) {
          setVoiceError(requestError instanceof Error ? requestError.message : "Unable to process voice input.");
        } finally {
          voiceSessionRef.current = null;
          pushToTalkActiveRef.current = false;
          initializingRef.current = false;
          setRecording(false);
        }
      };
      recorderRef.current = recorder;
      streamRef.current = stream;
      voiceSessionRef.current = session.session_id;
      recordingStartedRef.current = Date.now();
      setRecording(true);
      initializingRef.current = false;
      recorder.start();
    } catch (requestError) {
      if (initializationTokenRef.current !== token) {
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        initializingRef.current = false;
        pushToTalkActiveRef.current = false;
        setRecording(false);
        return;
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
      const sessionId = voiceSessionRef.current;
      if (sessionId) await window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
      voiceSessionRef.current = null;
      recorderRef.current = null;
      initializingRef.current = false;
      pushToTalkActiveRef.current = false;
      setRecording(false);
      setVoiceError(requestError instanceof Error ? requestError.message : "Microphone permission was denied.");
    }
  };

  const stopRecording = () => {
    if (initializingRef.current) {
      initializationTokenRef.current += 1;
      initializingRef.current = false;
      pushToTalkActiveRef.current = false;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      const sessionId = voiceSessionRef.current;
      if (sessionId) void window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
      voiceSessionRef.current = null;
      streamRef.current = null;
      recorderRef.current = null;
      setRecording(false);
      return;
    }
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
      recorderRef.current = null;
    }
    pushToTalkActiveRef.current = false;
    setRecording(false);
  };

  const cancelRecording = async () => {
    initializationTokenRef.current += 1;
    initializingRef.current = false;
    pushToTalkActiveRef.current = false;
    const sessionId = voiceSessionRef.current;
    cancelledRecordingRef.current = true;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (sessionId) await window.jarvis?.cancelVoiceSession(sessionId).catch(() => {});
    if (recorderRef.current && recorderRef.current.state !== "inactive") recorderRef.current.stop();
    recorderRef.current = null;
    streamRef.current = null;
    voiceSessionRef.current = null;
    setRecording(false);
  };

  const reviewPendingMemory = async (item, accept) => {
    try {
      const candidate = pendingDrafts[item.id] || item.candidate;
      if (candidate !== item.candidate) {
        await window.jarvis?.updatePendingMemory(item.id, candidate);
      }
      if (accept) await window.jarvis?.confirmPendingMemory(item.id);
      else await window.jarvis?.rejectPendingMemory(item.id);
      setPendingDrafts((current) => {
        const next = { ...current };
        delete next[item.id];
        return next;
      });
      refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Memory review failed.");
    }
  };

  const importTimetable = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setScheduleError("");
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      await window.jarvis?.importTimetable(
        bytes,
        file.name,
        file.name.replace(/\.[^.]+$/, ""),
        Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      );
      refresh();
    } catch (requestError) {
      setScheduleError(requestError instanceof Error ? requestError.message : "Timetable import failed.");
    } finally {
      event.target.value = "";
    }
  };

  const saveTask = async (event) => {
    event.preventDefault();
    if (!taskTitle.trim()) return;
    try {
      const task = {
        title: taskTitle.trim(),
        due_at: taskDue ? new Date(taskDue).toISOString() : null,
        estimated_duration: taskDuration ? Number(taskDuration) : null,
        actual_duration: taskActualDuration ? Number(taskActualDuration) : null,
        priority: Number(taskPriority),
        status: taskStatus,
        category: taskCategory.trim() || "general",
        project_id: taskProjectId ? Number(taskProjectId) : null,
      };
      if (editingTask) {
        await window.jarvis?.updateTask(editingTask.id, { ...editingTask, ...task });
      } else {
        await window.jarvis?.createTask(task);
      }
      setTaskTitle("");
      setTaskDue("");
      setTaskDuration("");
      setTaskActualDuration("");
      setTaskPriority(3);
      setTaskStatus("not_started");
      setTaskCategory("general");
      setTaskProjectId("");
      setEditingTask(null);
      refresh();
    } catch (requestError) {
      setScheduleError(requestError instanceof Error ? requestError.message : "Task could not be saved.");
    }
  };

  const saveEvent = async (event) => {
    event.preventDefault();
    if (!eventTitle.trim() || !eventStart || !eventEnd) return;
    const start_datetime = new Date(eventStart).toISOString();
    const end_datetime = new Date(eventEnd).toISOString();
    if (editingEvent?.recurrence_rule) {
      if (!editingEvent.occurrence_date) {
        setScheduleError("This recurring event occurrence has no occurrence date and cannot be changed safely.");
        return;
      }
      if (!window.confirm(`Change only this occurrence of "${editingEvent.title}" on ${editingEvent.occurrence_date}?`)) return;
      try {
        await window.jarvis?.updateEventException(
          editingEvent.id,
          editingEvent.occurrence_date,
          {
            cancelled: false,
            title: eventTitle.trim(),
            start_datetime,
            end_datetime,
          },
        );
        setEventTitle("");
        setEventStart("");
        setEventEnd("");
        setEventType("event");
        setEventLocation("");
        setEditingEvent(null);
        setScheduleError("");
        refresh();
      } catch (requestError) {
        setScheduleError(requestError instanceof Error ? requestError.message : "Event occurrence could not be saved.");
      }
      return;
    }
    const values = {
      title: eventTitle.trim(),
      description: editingEvent?.description || "",
      event_type: eventType,
      start_datetime,
      end_datetime,
      timezone: getSystemTimezone(),
      recurrence_rule: editingEvent?.recurrence_rule || null,
      location: eventLocation.trim(),
      source_id: editingEvent?.source_id || null,
      timetable_import_id: editingEvent?.timetable_import_id || null,
    };
    try {
      if (editingEvent) await window.jarvis?.updateEvent(editingEvent.id, values);
      else await window.jarvis?.createEvent(values);
      setEventTitle("");
      setEventStart("");
      setEventEnd("");
      setEventType("event");
      setEventLocation("");
      setEditingEvent(null);
      setScheduleError("");
      refresh();
    } catch (requestError) {
      setScheduleError(requestError instanceof Error ? requestError.message : "Event could not be saved.");
    }
  };

  const editEvent = (item) => {
    setEditingEvent(item);
    setEventTitle(item.title);
    setEventStart(dateTimeLocalValue(item.start_datetime));
    setEventEnd(dateTimeLocalValue(item.end_datetime));
    setEventType(item.event_type || "event");
    setEventLocation(item.location || "");
  };

  const editTask = (item) => {
    setEditingTask(item);
    setTaskTitle(item.title);
    setTaskDue(item.due_at ? dateTimeLocalValue(item.due_at) : "");
    setTaskDuration(item.estimated_duration?.toString() || "");
    setTaskActualDuration(item.actual_duration?.toString() || "");
    setTaskPriority(item.priority);
    setTaskStatus(item.status);
    setTaskCategory(item.category || "general");
    setTaskProjectId(item.project_id?.toString() || "");
  };

  const saveSchedulePreferences = async (event) => {
    event.preventDefault();
    try {
      const saved = await window.jarvis?.updateSchedulePreferences({
        ...schedulePreferences,
        timezone: getSystemTimezone(),
        work_start: schedulePreferences.work_start || null,
        work_end: schedulePreferences.work_end || null,
        buffer_before_minutes: Number(schedulePreferences.buffer_before_minutes || 0),
        buffer_after_minutes: Number(schedulePreferences.buffer_after_minutes || 0),
        working_days: schedulePreferences.working_days,
        breaks: (schedulePreferences.breaks || []).map((item) => ({
          ...item,
          duration_minutes: Number(item.duration_minutes),
        })),
      });
      if (saved) {
        setSchedulePreferences(saved);
        setScheduleSaved(true);
        setTimeout(() => setScheduleSaved(false), 1800);
        refresh();
      }
    } catch (requestError) {
      setAvailabilityError(requestError instanceof Error ? requestError.message : "Schedule preferences could not be saved.");
    }
  };

  const generatePlan = async (planType) => {
    setPlanningBusy(true);
    setPlanError("");
    try {
      const requestedDate = localDateInTimezone(getSystemTimezone());
      const result = await window.jarvis?.proposePlan(
        planType,
        requestedDate,
        getSystemTimezone(),
      );
      if (!result) throw new Error("The planning service returned no proposal.");
      setPlan(result);
    } catch (requestError) {
      setPlanError(requestError instanceof Error ? requestError.message : "Plan could not be generated.");
    } finally {
      setPlanningBusy(false);
    }
  };

  const approvePlan = async () => {
    if (!plan) return;
    try {
      setPlan(await window.jarvis?.approvePlan(plan.id));
      refresh();
    } catch (requestError) {
      setPlanError(requestError instanceof Error ? requestError.message : "Plan approval failed.");
    }
  };

  const rejectPlan = async () => {
    if (!plan) return;
    try {
      setPlan(await window.jarvis?.rejectPlan(plan.id));
      refresh();
    } catch (requestError) {
      setPlanError(requestError instanceof Error ? requestError.message : "Plan rejection failed.");
    }
  };

  const movePlanBlock = async (block, value) => {
    if (!plan || !value) return;
    try {
      const updated = await window.jarvis?.movePlanBlock(
        plan.id,
        block.id,
        new Date(value).toISOString(),
      );
      if (updated) setPlan(updated);
    } catch (requestError) {
      setPlanError(requestError instanceof Error ? requestError.message : "Plan block could not be moved.");
    }
  };

  const saveReminder = async (event) => {
    event.preventDefault();
    if (!reminderTitle.trim() || !reminderDue) return;
    try {
      await window.jarvis?.createReminder({
        title: reminderTitle.trim(),
        body: reminderBody.trim(),
        due_at: new Date(reminderDue).toISOString(),
        timezone: getSystemTimezone(),
        recurrence_rule: reminderRecurrence || null,
      });
      setReminderTitle("");
      setReminderBody("");
      setReminderDue("");
      setReminderRecurrence("");
      setReminderError("");
      refresh();
    } catch (requestError) {
      setReminderError(requestError instanceof Error ? requestError.message : "Reminder could not be saved.");
    }
  };

  const updateReminderSetting = async (enabled) => {
    try {
      const result = await window.jarvis?.updateReminderSettings(enabled);
      if (result) setRemindersEnabled(result.enabled);
    } catch (requestError) {
      setReminderError(requestError instanceof Error ? requestError.message : "Reminder settings could not be saved.");
    }
  };

  const updateReminder = async (operation, item) => {
    try {
      if (operation === "snooze") await window.jarvis?.snoozeReminder(item.id, 10);
      else if (operation === "dismiss") await window.jarvis?.dismissReminder(item.id);
      else if (operation === "complete") await window.jarvis?.completeReminder(item.id);
      else if (operation === "cancel") {
        if (!window.confirm(`Cancel reminder "${item.title}"?`)) return;
        await window.jarvis?.cancelReminder(item.id);
      }
      setReminderError("");
      refresh();
    } catch (requestError) {
      setReminderError(requestError instanceof Error ? requestError.message : "Reminder action failed.");
    }
  };

  const saveProject = async (event) => {
    event.preventDefault();
    if (!projectName.trim()) return;
    try {
      await window.jarvis?.createProject({ name: projectName.trim() });
      setProjectName("");
      refresh();
    } catch (requestError) {
      setScheduleError(requestError instanceof Error ? requestError.message : "Project could not be saved.");
    }
  };

  const downloadPersonalData = async () => {
    try {
      const data = await window.jarvis?.exportPersonalData();
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "jarvis-personal-data.json";
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Personal data export failed.");
    }
  };

  const deleteAllPersonalData = async () => {
    if (!window.confirm("Delete all memories, tasks, projects, events, and timetable imports? Conversation history will remain.")) return;
    try {
      const result = await window.jarvis?.deleteAllPersonalData();
      if (result?.warning) window.alert(result.warning);
      refresh();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Personal data deletion failed.");
    }
  };

  const timezone = getSystemTimezone();
  const loadFailures = Object.values(resourceStates)
    .filter((item) => item.status === "error")
    .map((item) => item.error);
  const selectedWorkingDays = schedulePreferences.working_days ?? [0, 1, 2, 3, 4, 5, 6];
  const today = localDateInTimezone(timezone);
  const now = new Date();
  const activeTasks = tasks.filter((item) => !["completed", "cancelled"].includes(item.status));
  const overdueTasks = activeTasks.filter((item) => item.due_at && new Date(item.due_at) < now);
  const upcomingDeadlines = activeTasks
    .filter((item) => item.due_at && new Date(item.due_at) >= now)
    .sort((left, right) => new Date(left.due_at) - new Date(right.due_at))
    .slice(0, 4);
  const tasksLoaded = resourceStates.tasks?.status === "ready";
  const projectsLoaded = resourceStates.projects?.status === "ready";
  const dueToday = allTasks.filter((item) =>
    item.due_at
    && dateInTimezone(item.due_at, timezone) === today
    && item.status !== "cancelled"
  );
  const completedDueToday = dueToday.filter((item) => item.status === "completed").length;
  const completedToday = allTasks.filter((item) =>
    item.completed_at
    && dateInTimezone(item.completed_at, timezone) === today
  ).length;
  const dailyProgress = dueToday.length
    ? Math.round((completedDueToday / dueToday.length) * 100)
    : 0;
  const todayAgenda = (availability?.busy_events || [])
    .slice()
    .sort((left, right) => new Date(left.start) - new Date(right.start));
  const upcomingEvents = events
    .filter((item) => new Date(item.end_datetime) >= now)
    .sort((left, right) => new Date(left.start_datetime) - new Date(right.start_datetime))
    .slice(0, 4);
  const activeProjects = projects.filter((item) => item.status === "active").slice(0, 4);
  const projectSummaryById = new Map(projectSummaries.map((item) => [item.project.id, item]));
  const overview = <>
    <section className="welcome-card"><div className="welcome-glow"/><div className="welcome-copy">
      <span className="eyebrow">YOUR DAY · {new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</span><h2>How can I help you today?</h2>
      <p>Your agenda, available time, deadlines, and project work—based on the information saved in JARVIS.</p>
    </div><div className="large-mark"><Sparkles size={42}/></div></section>

    <div className="overview-metrics">
      <div className="overview-metric"><small>Free time today</small><b>{availability ? `${Math.floor(availability.available_minutes / 60)}h ${availability.available_minutes % 60}m` : "Unavailable"}</b><span>{availability ? availability.timezone : availabilityError || "Waiting for schedule data"}</span></div>
      <div className="overview-metric"><small>Overdue tasks</small><b>{tasksLoaded ? overdueTasks.length : "—"}</b><span>{tasksLoaded ? (overdueTasks.length ? "Needs attention" : "No overdue active tasks") : "Task data unavailable"}</span></div>
      <div className="overview-metric"><small>Tasks due today</small><b>{tasksLoaded ? `${completedDueToday} / ${dueToday.length}` : "—"}</b><span>{tasksLoaded ? `${completedToday} completed today` : "Task data unavailable"}</span></div>
      <div className="overview-metric"><small>Active projects</small><b>{projectsLoaded ? projects.filter((item) => item.status === "active").length : "—"}</b><span>{projectsLoaded ? "Tracked from project records" : "Project data unavailable"}</span></div>
    </div>
    <div className="overview-progress"><div><span>Today's deadlines</span><b>{tasksLoaded ? (dueToday.length ? `${dailyProgress}%` : "No tasks due today") : "Unavailable"}</b></div><div className="progress-track"><span style={{ width: `${tasksLoaded ? dailyProgress : 0}%` }}/></div></div>

    <div className="overview-grid">
      <section className="overview-card">
        <h3>Today's agenda</h3>
        <p>Calendar commitments and approved task blocks.</p>
        <div className="overview-list">{todayAgenda.slice(0, 5).map((item) => <div className="overview-row" key={`${item.id}-${item.start}`}><b>{new Date(item.start).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</b><span>{item.title}<small>{new Date(item.end).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</small></span></div>)}{resourceStates.availability?.status === "loading" && !availability && <span className="muted">Loading today’s commitments...</span>}{resourceStates.availability?.status === "ready" && todayAgenda.length === 0 && <span className="muted">No saved commitments for today.</span>}</div>
        <button className="small-button" onClick={() => setActivePage("Schedule")}>Open schedule</button>
      </section>
      <section className="overview-card">
        <h3>Urgent tasks</h3>
        <p>Ranked from saved priority, deadlines, effort, and dependencies.</p>
        <div className="overview-list">{activeTasks.slice(0, 4).map((item) => <div className="overview-row" key={item.id}><span>{item.title}<small>{item.priority_level} priority{item.due_at ? ` · due ${new Date(item.due_at).toLocaleDateString()}` : " · no due date"}</small></span></div>)}{resourceStates.tasks?.status === "loading" && <span className="muted">Loading tasks...</span>}{resourceStates.tasks?.status === "ready" && activeTasks.length === 0 && <span className="muted">No active tasks saved.</span>}</div>
        <button className="small-button" onClick={() => setActivePage("Schedule")}>Manage tasks</button>
      </section>
      <section className="overview-card">
        <h3>Upcoming deadlines</h3>
        <p>Active tasks with recorded due dates.</p>
        <div className="overview-list">{upcomingDeadlines.map((item) => <div className="overview-row" key={item.id}><span>{item.title}<small>{new Date(item.due_at).toLocaleString()}</small></span></div>)}{resourceStates.tasks?.status === "loading" && <span className="muted">Loading task deadlines...</span>}{tasksLoaded && upcomingDeadlines.length === 0 && <span className="muted">No upcoming task deadlines recorded.</span>}</div>
      </section>
      <section className="overview-card">
        <h3>Upcoming events</h3>
        <p>Saved timetable and calendar commitments.</p>
        <div className="overview-list">{upcomingEvents.map((item) => <div className="overview-row" key={`${item.id}-${item.occurrence_date || item.start_datetime}`}><span>{item.title}<small>{new Date(item.start_datetime).toLocaleString()}</small></span></div>)}{resourceStates.events?.status === "loading" && <span className="muted">Loading upcoming events...</span>}{resourceStates.events?.status === "ready" && upcomingEvents.length === 0 && <span className="muted">No upcoming events recorded.</span>}</div>
      </section>
      <section className="overview-card">
        <h3>Active projects</h3>
        <p>Progress and next actions calculated from saved task records.</p>
        <div className="overview-list">{activeProjects.map((item) => {
          const summary = projectSummaryById.get(item.id);
          return <div className="overview-row" key={item.id}><span>{item.name}<small>{summary?.progress_percent == null ? "No task progress data" : `${summary.progress_percent}% complete · ${summary.active_tasks.length} active task(s)`}{summary?.next_recommended_action ? ` · Next: ${summary.next_recommended_action.title}` : ""}</small></span></div>;
        })}{resourceStates.projects?.status === "loading" && <span className="muted">Loading projects...</span>}{resourceStates.projects?.status === "ready" && activeProjects.length === 0 && <span className="muted">No active projects saved.</span>}</div>
        {projectSummaryError && <span className="muted">{projectSummaryError}</span>}
        <button className="small-button" onClick={() => setActivePage("Schedule")}>View projects</button>
      </section>
    </div>

    <SectionHeading title="Quick actions" description="Common things you can ask JARVIS to do." />
    <div className="quick-grid">
      <button className="quick-card" onClick={() => setActivePage("Chat")}><Mic/><b>Start chat</b><span>Talk to your assistant</span></button>
      <button className="quick-card" onClick={() => setActivePage("Schedule")}><CalendarDays/><b>Plan my day</b><span>Review availability and plans</span></button>
      <button className="quick-card" onClick={() => setActivePage("Memory")}><Brain/><b>Review memory</b><span>Manage saved context</span></button>
    </div>
  </>;

  const chat = <><SectionHeading title="Chat with JARVIS" description="Conversation is processed by your local backend." />
    <div className="chat-box">{messages.length === 0 && <div className="assistant-message"><div className="tiny-mark"><Sparkles size={15}/></div><div><b>JARVIS</b><p>Systems initialized. How can I help?</p></div></div>}
      {messages.map((item, index) => <div className={`chat-message ${item.role}`} key={`${item.role}-${index}`}><b>{item.role === "user" ? "YOU" : "JARVIS"}</b><p>{item.content}</p></div>)}
      {sending && <div className="chat-message assistant"><b>JARVIS</b><p className="muted">Thinking...</p></div>}
      {error && <div className="chat-error">{error}</div>}
      {voiceError && <div className="chat-error">{voiceError}</div>}
      <form className="composer" onSubmit={sendMessage}><button type="button" className={`voice-button ${recording ? "active" : ""}`} onClick={recording ? stopRecording : startRecording} title={recording ? "Stop recording and submit" : "Start voice input"} disabled={sending || speaking}>{recording ? <Square size={14}/> : <Mic size={14}/>}</button>{recording && <button type="button" className="voice-button active" onClick={cancelRecording} title="Cancel recording">×</button>}<input value={message} onChange={(event) => setMessage(event.target.value)} placeholder={recording ? `Listening... ${recordingElapsed}s` : "Message JARVIS..."} /><button type="submit" disabled={!message.trim() || sending}>{sending ? "..." : "Send"}</button>{speaking && <button type="button" className="voice-button active" onClick={stopSpeaking} title="Stop speaking"><Volume2 size={14}/></button>}</form>
    </div>
    {confirmation && <div className="confirmation-card"><b>Approval required</b><p>JARVIS wants to use <strong>{confirmation.tool}</strong> with:</p><pre>{JSON.stringify(confirmation.arguments, null, 2)}</pre><small>Expires in {approvalRemaining ?? "..."} seconds</small>
      <button type="button" disabled={approvalBusy} onClick={rejectVoiceOrTextAction}>Reject</button>
      <button type="button" disabled={approvalBusy} onClick={approveVoiceOrTextAction}>{approvalBusy ? "Processing..." : "Approve"}</button>
    </div>}
    <SectionHeading title="Saved conversations" description="Conversation history persists locally." action={<button className="small-button" onClick={async () => { const created = await window.jarvis?.createConversation?.(); if (created) { setConversationId(created.id); setMessages([]); refresh(); } }}>New</button>} />
    <div className="activity-list">{conversations.map((conversation) => <div className="history-row" key={conversation.id}><button className="history-item" onClick={() => loadConversation(conversation.id)}>{conversation.title}</button><button className="icon-button" title="Rename" onClick={async () => { const title = window.prompt("Conversation name", conversation.title); if (title) { await window.jarvis?.renameConversation(conversation.id, title); refresh(); } }}><Pencil size={13}/></button><button className="icon-button danger" title="Delete" onClick={async () => { if (window.confirm("Delete this conversation?")) { await window.jarvis?.deleteConversation(conversation.id); if (conversation.id === conversationId) { setConversationId(null); setMessages([]); } refresh(); } }}><Trash2 size={13}/></button></div>)}{resourceStates.conversations?.status === "loading" && <span className="muted">Loading conversations...</span>}{resourceStates.conversations?.status === "ready" && conversations.length === 0 && <span className="muted">No saved conversations yet.</span>}</div>
  </>;

  const filteredMemories = memories.filter((item) =>
    (!memoryCategory || item.category === memoryCategory)
    && `${item.key} ${item.content} ${item.category}`.toLowerCase().includes(memoryQuery.toLowerCase())
  );
  const memory = <>
    <SectionHeading title="Memory Explorer" description="Review what JARVIS remembers, why it is stored, and its source." action={<button className="small-button" onClick={() => { const next = !showArchivedMemories; setShowArchivedMemories(next); loadResource("memories", () => window.jarvis?.memories(next), setMemories, "Memories could not be loaded."); }}>{showArchivedMemories ? "Hide archived" : "Show archived"}</button>} />
    <div className="quick-grid">
      <div className="quick-card"><b>{resourceStates.memoryDashboard?.status === "ready" ? memoryDashboard?.total ?? memories.length : "—"}</b><span>Active memories</span></div>
      {(memoryDashboard?.by_category || []).map((item) => <button className="quick-card" key={item.category} onClick={() => setMemoryCategory(memoryCategory === item.category ? "" : item.category)}><b>{item.count}</b><span>{item.category}</span></button>)}
      <button className="quick-card" onClick={() => setMemoryCategory("")}><b>All</b><span>Categories</span></button>
    </div>
    <div className="memory-grid">
      <div className="settings-card"><h3>Recently added</h3>{(memoryDashboard?.recent || []).map((item) => <small key={item.id}>{item.title} · {item.created_at}</small>)}{resourceStates.memoryDashboard?.status === "loading" && <span className="muted">Loading memory summary...</span>}{resourceStates.memoryDashboard?.status === "ready" && !memoryDashboard?.recent?.length && <span className="muted">No recent memories.</span>}</div>
      <div className="settings-card"><h3>Recently updated</h3>{(memoryDashboard?.recently_updated || []).map((item) => <small key={item.id}>{item.title} · {item.updated_at}</small>)}{resourceStates.memoryDashboard?.status === "loading" && <span className="muted">Loading memory summary...</span>}{resourceStates.memoryDashboard?.status === "ready" && !memoryDashboard?.recently_updated?.length && <span className="muted">No updates yet.</span>}</div>
      <div className="settings-card"><h3>Expiring soon</h3>{(memoryDashboard?.expiring || []).map((item) => <small key={item.id}>{item.title} · expires {item.expires_at}</small>)}{resourceStates.memoryDashboard?.status === "loading" && <span className="muted">Loading memory summary...</span>}{resourceStates.memoryDashboard?.status === "ready" && !memoryDashboard?.expiring?.length && <span className="muted">No temporary memories expiring in seven days.</span>}</div>
    </div>
    <SectionHeading title="Pending confirmations" description="Sensitive, uncertain, or conflicting suggestions require your review." />
    <div className="memory-grid">{pendingMemories.map((item) => {
      const draft = pendingDrafts[item.id] || item.candidate;
      return <div className="memory-card" key={item.id}>
        <div><b>{draft.title}</b><small>{draft.category} · {item.reason}</small></div>
        {item.existing_memory && <p>Current value: {item.existing_memory.content}</p>}
        <input value={draft.title} onChange={(event) => setPendingDrafts((current) => ({ ...current, [item.id]: { ...draft, title: event.target.value } }))} aria-label="Suggested memory title" />
        <textarea value={draft.content} onChange={(event) => setPendingDrafts((current) => ({ ...current, [item.id]: { ...draft, content: event.target.value } }))} aria-label="Suggested memory content" />
        <small>Source: {draft.source_type}{draft.source_id ? ` · ${draft.source_id}` : ""}</small>
        <div><button className="small-button primary" onClick={() => reviewPendingMemory(item, true)}>Save / confirm</button><button className="icon-button danger" onClick={() => reviewPendingMemory(item, false)}>Reject</button></div>
      </div>;
    })}{resourceStates.pendingMemories?.status === "loading" && <span className="muted">Loading pending suggestions...</span>}{resourceStates.pendingMemories?.status === "ready" && pendingMemories.length === 0 && <span className="muted">No memory suggestions need review.</span>}</div>
    <SectionHeading title="Saved memories" description="Search, edit, archive, or delete individual records." />
    <div className="toolbar"><input value={memoryQuery} onChange={(event) => setMemoryQuery(event.target.value)} placeholder="Search memories..." /></div>
    <div className="memory-grid">{filteredMemories.map((item) => <div className="memory-card" key={item.id}>
      <div><b>{item.title || item.key}</b><small>{item.category} · {item.memory_type}</small></div><p>{item.content}</p>
      <small>Source: {item.source_type}{item.source_id ? ` · ${item.source_id}` : ""}{item.is_temporary ? ` · expires ${item.expires_at || "soon"}` : ""}</small>
      <div>
        <button className="icon-button" onClick={() => setEditingMemory(item)}><Pencil size={13}/> Edit</button>
        <button className="icon-button" onClick={async () => { const versions = await runSafely(() => window.jarvis?.memoryHistory(item.id)); if (versions) setMemoryHistory({ title: item.title || item.key, versions }); }}><History size={13}/> History</button>
        <button className="icon-button" onClick={async () => { if (await runSafely(() => window.jarvis?.archiveMemory(item.id, true))) refresh(); }}><Archive size={13}/> Archive</button>
        <button className="icon-button danger" onClick={async () => { if (await runSafely(() => window.jarvis?.deleteMemory(item.id))) refresh(); }}><Trash2 size={13}/> Delete</button>
      </div>
    </div>)}{resourceStates.memories?.status === "loading" && <span className="muted">Loading memories...</span>}{resourceStates.memories?.status === "ready" && filteredMemories.length === 0 && <span className="muted">No matching memories.</span>}</div>
    {memoryHistory && <div className="settings-card"><h3>Change history: {memoryHistory.title}</h3>{memoryHistory.versions.map((version) => <div className="activity-item" key={version.id}><span><b>{version.change_reason}</b><small>{version.changed_at}</small><pre>{JSON.stringify(version.previous_value, null, 2)}</pre></span></div>)}{memoryHistory.versions.length === 0 && <span className="muted">No edits recorded.</span>}<button className="small-button" onClick={() => setMemoryHistory(null)}>Close history</button></div>}
    {editingMemory && <MemoryEditor memory={editingMemory} onClose={() => setEditingMemory(null)} onError={(message) => setError(message)} onSaved={() => { setEditingMemory(null); refresh(); }} />}
  </>;

  const schedule = <>
    <SectionHeading title="Schedule" description="Manage recurring classes, tasks, deadlines, and active projects." />
    {scheduleError && <div className="chat-error">{scheduleError}</div>}
    {availabilityError && <div className="chat-error">{availabilityError}</div>}
    <div className="settings-card">
      <h3>Available time today</h3>
      {availability && <p className="muted">{availability.timezone} · {Math.floor(availability.available_minutes / 60)}h {availability.available_minutes % 60}m available{availability.working_hours_configured ? " within configured work hours" : ` using fallback ${schedulePreferences.default_planning_start || "09:00"}–${schedulePreferences.default_planning_end || "21:00"}`}</p>}
      {availability?.free_windows.map((window) => <small key={window.start}>{new Date(window.start).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} – {new Date(window.end).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} · {window.duration_minutes} min</small>)}
      {resourceStates.availability?.status === "loading" && !availability && <span className="muted">Calculating availability...</span>}
      {resourceStates.availability?.status === "error" && availability && <span className="muted">Showing the last successful availability result; refresh failed.</span>}
      {availability && availability.free_windows.length === 0 && <span className="muted">No free windows in the configured period.</span>}
    </div>
    <form className="settings-card" onSubmit={saveSchedulePreferences}>
      <h3>Availability preferences</h3>
      <p className="muted">Timezone follows Windows. Until custom work hours are set, availability uses the default planning window below instead of the full day.</p>
      <label>System timezone<input value={getSystemTimezone()} readOnly /></label>
      <label>Working days</label>
      <div className="settings-row weekday-options">
        {weekdays.map((day, index) => <label className="weekday-option" key={day}>
          <input type="checkbox" checked={selectedWorkingDays.includes(index)} onChange={(event) => {
            const nextDays = event.target.checked
              ? [...selectedWorkingDays, index]
              : selectedWorkingDays.filter((item) => item !== index);
            setSchedulePreferences((current) => ({ ...current, working_days: nextDays.sort((left, right) => left - right) }));
          }} />
          {day}
        </label>)}
      </div>
      <div className="settings-row">
        <label>Work starts<input type="time" value={schedulePreferences.work_start || ""} onChange={(event) => setSchedulePreferences((current) => ({ ...current, work_start: event.target.value || null }))} /></label>
        <label>Work ends<input type="time" value={schedulePreferences.work_end || ""} onChange={(event) => setSchedulePreferences((current) => ({ ...current, work_end: event.target.value || null }))} /></label>
      </div>
      <div className="settings-row">
        <label>Default plan starts<input type="time" value={schedulePreferences.default_planning_start || "09:00"} onChange={(event) => setSchedulePreferences((current) => ({ ...current, default_planning_start: event.target.value }))} /></label>
        <label>Default plan ends<input type="time" value={schedulePreferences.default_planning_end || "21:00"} onChange={(event) => setSchedulePreferences((current) => ({ ...current, default_planning_end: event.target.value }))} /></label>
      </div>
      <div className="settings-row">
        <label>Buffer before events (min)<input type="number" min="0" max="180" value={schedulePreferences.buffer_before_minutes || 0} onChange={(event) => setSchedulePreferences((current) => ({ ...current, buffer_before_minutes: Number(event.target.value) }))} /></label>
        <label>Buffer after events (min)<input type="number" min="0" max="180" value={schedulePreferences.buffer_after_minutes || 0} onChange={(event) => setSchedulePreferences((current) => ({ ...current, buffer_after_minutes: Number(event.target.value) }))} /></label>
      </div>
      <div className="settings-row">
        <label>Buffer between planned tasks (min)<input type="number" min="0" max="60" value={schedulePreferences.task_buffer_minutes ?? 10} onChange={(event) => setSchedulePreferences((current) => ({ ...current, task_buffer_minutes: Number(event.target.value) }))} /></label>
        <label>Daily task planning limit (min)<input type="number" min="30" max="720" value={schedulePreferences.planning_daily_limit_minutes ?? 240} onChange={(event) => setSchedulePreferences((current) => ({ ...current, planning_daily_limit_minutes: Number(event.target.value) }))} /></label>
      </div>
      <SectionHeading title="Breaks" description="Add as many recurring breaks as needed." />
      {(schedulePreferences.breaks || []).map((item, breakIndex) => <div className="settings-card break-card" key={`break-${breakIndex}`}>
        <div className="settings-row">
          <label>Starts<input type="time" value={item.start_time} onChange={(event) => setSchedulePreferences((current) => ({
            ...current,
            breaks: current.breaks.map((breakItem, index) => index === breakIndex ? { ...breakItem, start_time: event.target.value } : breakItem),
          }))} /></label>
          <label>Duration (min)<input type="number" min="1" max="240" value={item.duration_minutes} onChange={(event) => setSchedulePreferences((current) => ({
            ...current,
            breaks: current.breaks.map((breakItem, index) => index === breakIndex ? { ...breakItem, duration_minutes: Number(event.target.value) } : breakItem),
          }))} /></label>
          <button type="button" className="icon-button danger" onClick={() => setSchedulePreferences((current) => ({
            ...current,
            breaks: current.breaks.filter((_, index) => index !== breakIndex),
          }))}>Remove break</button>
        </div>
        <div className="settings-row weekday-options">
          {weekdays.map((day, index) => <label className="weekday-option" key={day}>
            <input type="checkbox" checked={(item.days || []).includes(index)} onChange={(event) => setSchedulePreferences((current) => ({
              ...current,
              breaks: current.breaks.map((breakItem, currentIndex) => currentIndex === breakIndex
                ? { ...breakItem, days: event.target.checked
                  ? [...(breakItem.days || []), index].sort((left, right) => left - right)
                  : (breakItem.days || []).filter((dayIndex) => dayIndex !== index) }
                : breakItem),
            }))} />
            {day}
          </label>)}
        </div>
      </div>)}
      <button type="button" className="small-button" onClick={() => setSchedulePreferences((current) => ({
        ...current,
        breaks: [...(current.breaks || []), { days: [0, 1, 2, 3, 4, 5, 6], start_time: "12:00", duration_minutes: 30 }],
      }))}>Add break</button>
      <button className="small-button primary">{scheduleSaved ? "Saved" : "Save availability preferences"}</button>
    </form>
    <SectionHeading title="Planning" description="Plans are proposals; they do not reserve time until you approve them." />
    <div className="settings-card">
      <button className="small-button primary" disabled={planningBusy} onClick={() => generatePlan("day")}>{planningBusy ? "Planning..." : "Plan today"}</button>
      <button className="small-button" disabled={planningBusy} onClick={() => generatePlan("week")}>Plan next 7 days</button>
      {planError && <div className="chat-error">{planError}</div>}
      {resourceStates.plan?.status === "loading" && !plan && <span className="muted">Loading saved plan...</span>}
      {plan && <div>
        <h3>{plan.plan_type === "week" ? "Weekly proposal" : "Daily proposal"} · {plan.start_date}{plan.end_date !== plan.start_date ? ` – ${plan.end_date}` : ""}</h3>
        <p className="muted">{plan.summary} · {plan.status}</p>
        {plan.blocks.map((block) => <div className="activity-item" key={block.id}>
          <span title={(block.priority_explanation || []).join(" ")}>
            <b>{block.task_title}</b>
            <small>{new Date(block.start_datetime).toLocaleString()} · {block.estimated_duration} min</small>
          </span>
          {plan.status === "proposed" && <input type="datetime-local" value={dateTimeLocalValue(block.start_datetime)} onChange={(event) => movePlanBlock(block, event.target.value)} aria-label={`Move ${block.task_title}`} />}
        </div>)}
        {plan.details?.unscheduled?.map((item) => <small key={`unscheduled-${item.task_id}`}>Not scheduled: {item.title} — {item.reason}</small>)}
        {plan.details?.blocked?.map((item) => <small key={`blocked-${item.task_id}`}>Blocked: {item.title} — {item.reason}</small>)}
        {plan.details?.already_scheduled?.map((item) => <small key={`scheduled-${item.task_id}`}>Already scheduled: {item.title}</small>)}
        {plan.status === "proposed" && <div>
          <button className="small-button primary" disabled={planningBusy || plan.blocks.length === 0} onClick={approvePlan}>Approve plan</button>
          <button className="small-button" disabled={planningBusy} onClick={rejectPlan}>Reject proposal</button>
        </div>}
      </div>}
    </div>
    <SectionHeading title="Reminders" description="Persistent reminders recover from JARVIS restarts and missed laptop wake times." />
    {(backend !== "Connected" || (reminderStatus && !reminderStatus.scheduler_running)) && <div className="chat-error">The backend or reminder scheduler is unavailable; reminders may not be running.</div>}
    {reminderError && <div className="chat-error">{reminderError}</div>}
    <form className="settings-card" onSubmit={saveReminder}>
      <label>Reminder<input value={reminderTitle} onChange={(event) => setReminderTitle(event.target.value)} placeholder="Submit assignment" required /></label>
      <label>Details<input value={reminderBody} onChange={(event) => setReminderBody(event.target.value)} placeholder="Optional reminder note" /></label>
      <div className="settings-row">
        <label>Time<input type="datetime-local" value={reminderDue} onChange={(event) => setReminderDue(event.target.value)} required /></label>
        <label>Repeat<select value={reminderRecurrence} onChange={(event) => setReminderRecurrence(event.target.value)}><option value="">Once</option><option value="FREQ=DAILY">Daily</option><option value="FREQ=WEEKLY;BYDAY=SU">Every Sunday</option></select></label>
      </div>
      <button className="small-button primary">Create reminder</button>
      <button type="button" className={`toggle ${remindersEnabled ? "on" : ""}`} onClick={() => updateReminderSetting(!remindersEnabled)}>{remindersEnabled ? "Reminders enabled" : "Reminders disabled"}</button>
    </form>
    <div className="activity-list">{reminders.map((item) => {
      const currentDelivery = ["pending", "claimed", "delivered"].includes(item.latest_delivery_status);
      return <div className="activity-item" key={item.id}>
        <span><b>{item.title}</b><small>{item.status} · {item.next_fire_at ? new Date(item.next_fire_at).toLocaleString() : "No upcoming delivery"}{item.recurrence_rule ? ` · ${item.recurrence_rule}` : ""}{item.task_title ? ` · Task: ${item.task_title}` : ""}{item.event_title ? ` · Event: ${item.event_title}` : ""}</small></span>
        {item.status === "active" && currentDelivery && <button className="icon-button" onClick={() => updateReminder("snooze", item)}>Snooze 10m</button>}
        {item.status === "active" && currentDelivery && <button className="icon-button" onClick={() => updateReminder("dismiss", item)}>Dismiss</button>}
        {item.status === "active" && <button className="icon-button" onClick={() => updateReminder("complete", item)}>Complete</button>}
        {item.status === "active" && <button className="icon-button danger" onClick={() => updateReminder("cancel", item)}>Cancel</button>}
      </div>;
    })}{resourceStates.reminders?.status === "loading" && <span className="muted">Loading reminders...</span>}{resourceStates.reminders?.status === "ready" && reminders.length === 0 && <span className="muted">No reminders saved.</span>}</div>
    <div className="settings-card">
      <h3>Import a timetable</h3><p className="muted">Supported: CSV, plain text, Markdown, and text-based PDF. Scanned PDFs and images are not supported.</p>
      <label>Timetable file<input type="file" accept=".csv,.txt,.md,.pdf" onChange={importTimetable} /></label>
    </div>
    {timetables.filter((item) => item.status === "preview").map((record) => {
      const draft = timetableDrafts[record.id] || record.preview;
      const confirmedImports = timetables.filter((item) => item.status === "confirmed" && item.id !== record.id);
      return <div className="settings-card" key={record.id}>
        <h3>Preview: {record.title}</h3><p>{record.source?.source_name} · {draft.events.length} sessions · {draft.timezone}</p>
        <label>Preview title<input value={draft.title} onChange={(event) => setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, title: event.target.value } }))} /></label>
        {draft.events.map((session, index) => <div className="settings-row" key={`${record.id}-${index}`}>
          <label>Class<input value={session.title} onChange={(event) => { const events = [...draft.events]; events[index] = { ...session, title: event.target.value }; setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, events } })); }} /></label>
          <label>Day<select value={session.day_of_week} onChange={(event) => { const events = [...draft.events]; events[index] = { ...session, day_of_week: Number(event.target.value) }; setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, events } })); }}>{["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, dayIndex) => <option value={dayIndex} key={day}>{day}</option>)}</select></label>
          <label>Start<input type="time" value={session.start_time} onChange={(event) => { const events = [...draft.events]; events[index] = { ...session, start_time: event.target.value }; setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, events } })); }} /></label>
          <label>End<input type="time" value={session.end_time} onChange={(event) => { const events = [...draft.events]; events[index] = { ...session, end_time: event.target.value }; setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, events } })); }} /></label>
          <label>Room<input value={session.location || ""} onChange={(event) => { const events = [...draft.events]; events[index] = { ...session, location: event.target.value }; setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, events } })); }} /></label>
        </div>)}
        <label>Replace timetable<select value={timetableDrafts[record.id]?.replaceImportId || ""} onChange={(event) => setTimetableDrafts((current) => ({ ...current, [record.id]: { ...draft, replaceImportId: event.target.value } }))}><option value="">Do not replace an existing timetable</option>{confirmedImports.map((item) => <option value={item.id} key={item.id}>{item.title}</option>)}</select></label>
        <button className="small-button primary" onClick={async () => { try { const { replaceImportId, ...preview } = draft; await window.jarvis?.updateTimetablePreview(record.id, preview); await window.jarvis?.confirmTimetable(record.id, replaceImportId); refresh(); } catch (requestError) { setScheduleError(requestError instanceof Error ? requestError.message : "Timetable could not be saved."); } }}>Confirm and save</button>
        <button className="small-button" onClick={async () => { if (await runSafely(() => window.jarvis?.archiveTimetable(record.id))) refresh(); }}>Discard preview</button>
      </div>;
    })}
    <SectionHeading title="Upcoming events" description="Recurring timetable sessions and events." />
    <form className="settings-card" onSubmit={saveEvent}>
      <h3>{editingEvent ? "Edit event" : "Add event"}</h3>
      <label>Title<input value={eventTitle} onChange={(event) => setEventTitle(event.target.value)} placeholder="Appointment or meeting" required /></label>
      <div className="settings-row">
        <label>Starts<input type="datetime-local" value={eventStart} onChange={(event) => setEventStart(event.target.value)} required /></label>
        <label>Ends<input type="datetime-local" value={eventEnd} onChange={(event) => setEventEnd(event.target.value)} required /></label>
      </div>
      {!editingEvent?.recurrence_rule && <div className="settings-row">
        <label>Type<input value={eventType} onChange={(event) => setEventType(event.target.value)} /></label>
        <label>Location<input value={eventLocation} onChange={(event) => setEventLocation(event.target.value)} /></label>
      </div>}
      {editingEvent?.recurrence_rule && <small className="muted">Only this occurrence will change; type and location remain unchanged.</small>}
      <div><button className="small-button primary">{editingEvent ? "Save event" : "Add event"}</button>{editingEvent && <button type="button" className="small-button" onClick={() => { setEditingEvent(null); setEventTitle(""); setEventStart(""); setEventEnd(""); setEventLocation(""); setEventType("event"); }}>Cancel edit</button>}</div>
    </form>
    <div className="activity-list">{events.map((item) => <div className="activity-item" key={`${item.id}-${item.occurrence_date || item.start_datetime}`}><CalendarDays size={16}/><span><b>{item.title}</b><small>{new Date(item.start_datetime).toLocaleString()} · {item.location || item.event_type}{item.recurrence_rule ? ` · recurring${item.has_exception ? " · modified occurrence" : ""}` : ""}</small></span><button className="icon-button" onClick={() => editEvent(item)}>Edit</button>{item.recurrence_rule && <button className="icon-button" onClick={async () => { if (item.occurrence_date && window.confirm(`Skip "${item.title}" on ${item.occurrence_date}?`)) { const result = await runSafely(() => window.jarvis?.updateEventException(item.id, item.occurrence_date, { cancelled: true })); if (result) refresh(); } }}>Skip date</button>}{item.has_exception && <button className="icon-button" onClick={async () => { if (await runSafely(() => window.jarvis?.deleteEventException(item.id, item.occurrence_date))) refresh(); }}>Reset occurrence</button>}<button className="icon-button danger" onClick={async () => { if (window.confirm(`Archive ${item.recurrence_rule ? "the recurring series for" : ""} "${item.title}"?`) && await runSafely(() => window.jarvis?.archiveEvent(item.id))) refresh(); }}>Archive</button></div>)}{resourceStates.events?.status === "loading" && <span className="muted">Loading events...</span>}{resourceStates.events?.status === "ready" && events.length === 0 && <span className="muted">No events saved.</span>}</div>
    <SectionHeading title="Tasks and deadlines" description="Due dates are stored and compared deterministically." />
    <form className="settings-card" onSubmit={saveTask}>
      <h3>{editingTask ? "Edit task" : "Add task"}</h3>
      <label>Title<input value={taskTitle} onChange={(event) => setTaskTitle(event.target.value)} placeholder="New task or assignment" required /></label>
      <div className="settings-row">
        <label>Deadline<input type="datetime-local" value={taskDue} onChange={(event) => setTaskDue(event.target.value)} /></label>
        <label>Estimated minutes<input type="number" min="1" max="1440" value={taskDuration} onChange={(event) => setTaskDuration(event.target.value)} placeholder="Optional" /></label>
        <label>Actual minutes<input type="number" min="0" max="1440" value={taskActualDuration} onChange={(event) => setTaskActualDuration(event.target.value)} placeholder="Optional" /></label>
        <label>Priority<select value={taskPriority} onChange={(event) => setTaskPriority(Number(event.target.value))}><option value="1">Low</option><option value="2">Low-medium</option><option value="3">Medium</option><option value="4">High</option><option value="5">Critical</option></select></label>
      </div>
      <div className="settings-row">
        <label>Status<select value={taskStatus} onChange={(event) => setTaskStatus(event.target.value)}><option value="inbox">Inbox</option><option value="not_started">Not started</option><option value="in_progress">In progress</option><option value="blocked">Blocked</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option></select></label>
        <label>Category<input value={taskCategory} onChange={(event) => setTaskCategory(event.target.value)} /></label>
        <label>Project<select value={taskProjectId} onChange={(event) => setTaskProjectId(event.target.value)}><option value="">No project</option>{projects.map((project) => <option value={project.id} key={project.id}>{project.name}</option>)}</select></label>
      </div>
      <div><button className="small-button primary">{editingTask ? "Save task" : "Add task"}</button>{editingTask && <button type="button" className="small-button" onClick={() => { setEditingTask(null); setTaskTitle(""); setTaskDue(""); setTaskDuration(""); setTaskActualDuration(""); setTaskPriority(3); setTaskStatus("not_started"); setTaskCategory("general"); setTaskProjectId(""); }}>Cancel edit</button>}</div>
    </form>
    <div className="activity-list">{tasks.map((item) => <div className="activity-item" key={item.id}><span title={(item.priority_explanation || []).join(" ")}><b>{item.title}</b><small>{item.due_at ? new Date(item.due_at).toLocaleString() : "No due date"} · {item.status} · {item.priority_level} priority · score {item.priority_score}</small></span>{item.status !== "completed" && item.status !== "cancelled" && <button className="icon-button" onClick={async () => { if (await runSafely(() => window.jarvis?.completeTask(item.id))) refresh(); }}>Complete</button>}<button className="icon-button" onClick={() => editTask(item)}>Edit</button><button className="icon-button danger" onClick={async () => { if (window.confirm(`Permanently delete "${item.title}"? This cannot be undone.`) && await runSafely(() => window.jarvis?.deleteTask(item.id))) refresh(); }}>Delete</button></div>)}{resourceStates.tasks?.status === "loading" && <span className="muted">Loading tasks...</span>}{resourceStates.tasks?.status === "ready" && tasks.length === 0 && <span className="muted">No tasks saved.</span>}</div>
    <SectionHeading title="Projects" description="Track active personal projects." />
    <form className="toolbar" onSubmit={saveProject}><input value={projectName} onChange={(event) => setProjectName(event.target.value)} placeholder="New project name" /><button className="small-button primary">Add project</button></form>
    {projectSummaryError && <div className="chat-error">{projectSummaryError}</div>}
    <div className="activity-list">{projects.map((item) => {
      const summary = projectSummaryById.get(item.id);
      return <div className="activity-item" key={item.id}><span><b>{item.name}</b><small>{item.status} · {summary?.progress_percent == null ? "No task progress data" : `${summary.progress_percent}% complete · ${summary.active_tasks.length} active · ${summary.completed_task_count} completed`}{summary?.project?.target_date ? ` · Target ${new Date(summary.project.target_date).toLocaleDateString()}` : ""}</small>{summary?.next_recommended_action && <small>Next: {summary.next_recommended_action.title}</small>}{summary?.upcoming_deadlines?.slice(0, 2).map((task) => <small key={task.id}>Deadline: {task.title} · {new Date(task.due_at).toLocaleString()}</small>)}</span><button className="icon-button" onClick={async () => { const name = window.prompt("Project name", item.name); if (name?.trim() && await runSafely(() => window.jarvis?.updateProject(item.id, { ...item, name: name.trim() }))) refresh(); }}>Edit</button><button className="icon-button danger" onClick={async () => { if (window.confirm(`Delete project "${item.name}"? Its tasks will be kept without a project.`) && await runSafely(() => window.jarvis?.deleteProject(item.id))) refresh(); }}>Delete</button></div>;
    })}{resourceStates.projects?.status === "loading" && <span className="muted">Loading projects...</span>}{resourceStates.projects?.status === "ready" && projects.length === 0 && <span className="muted">No projects saved.</span>}</div>
  </>;

  const skillsPage = <><SectionHeading title="Skills" description="Control which registered tools JARVIS may use." /><div className="skill-list">{skills.map((skill) => <div className="skill-row" key={skill.name}><div><b>{skill.name}</b><small>{skill.description} · {skill.permission}</small></div><button className={`toggle ${skill.enabled ? "on" : ""}`} onClick={async () => { await window.jarvis?.updateSkill(skill.name, !skill.enabled); refresh(); }}>{skill.enabled ? "Enabled" : "Disabled"}</button></div>)}{resourceStates.skills?.status === "loading" && <span className="muted">Loading skills...</span>}{resourceStates.skills?.status === "ready" && skills.length === 0 && <span className="muted">No skills are registered.</span>}</div></>;
  const activityPage = <><SectionHeading title="Activity" description="Persisted tool execution history." /><div className="activity-list">{activity.map((event, index) => <div className="activity-item" key={`${event.call_id}-${index}`}><span className={`dot ${event.result?.success ? "online" : ""}`}/><span><b>{event.tool}</b><small>{event.result?.success ? "Completed" : event.result?.error || "Failed"} · {event.timestamp}</small></span></div>)}{resourceStates.activity?.status === "loading" && <span className="muted">Loading activity...</span>}{resourceStates.activity?.status === "ready" && activity.length === 0 && <span className="muted">No activity yet.</span>}</div></>;
  const settingsPage = <SettingsView settings={settings} setSettings={setSettings} saved={settingsSaved} setSaved={setSettingsSaved} onExport={downloadPersonalData} onDeleteAll={deleteAllPersonalData} onError={(message) => setError(message)} />;

  return <div className="app-shell"><aside className="sidebar"><div className="brand"><div className="brand-mark"><Sparkles size={19}/></div><div><b>JARVIS</b><small>PERSONAL AI</small></div></div><div className="nav-label">WORKSPACE</div>{nav.map(([label, Icon]) => <button className={`nav-item ${activePage === label ? "active" : ""}`} key={label} onClick={() => setActivePage(label)}><Icon size={17}/><span>{label}</span></button>)}<div className="sidebar-bottom"><div className="connection"><span className={`dot ${backend === "Connected" ? "online" : ""}`}/><span>Backend {backend}</span></div><div className="shortcut"><Command size={13}/> Ctrl + Shift + Space <span>Companion</span></div></div></aside>
    <main className="main"><header className="topbar"><div><span className="eyebrow">PERSONAL WORKSPACE</span><h1>{activePage}</h1></div><div className="profile-chip"><span className="status-pulse"/>{assistantState}</div></header>
      {error && <div className="chat-error">{error}<button className="icon-button" onClick={() => setError("")}>Dismiss</button></div>}
      {loadFailures.length > 0 && <div className="chat-error" role="status"><span>{[...new Set(loadFailures)].join(" ")}</span> Previously loaded data is retained where available. <button className="small-button" onClick={refresh}>Retry loading data</button></div>}
      {activePage === "Overview" && overview}{activePage === "Chat" && chat}{activePage === "Memory" && memory}{activePage === "Schedule" && schedule}{activePage === "Skills" && skillsPage}{activePage === "Activity" && activityPage}{activePage === "Settings" && settingsPage}<footer><Shield size={14}/> Local-first architecture · Actions require permissions</footer></main></div>;
}

function MemoryEditor({ memory, onClose, onSaved, onError }) {
  const [form, setForm] = useState({ category: memory.category, key: memory.key, content: memory.content });
  return <div className="modal-backdrop"><form className="modal-card" onSubmit={async (event) => { event.preventDefault(); try { await window.jarvis?.updateMemory(memory.id, form); onSaved(); } catch (requestError) { onError(requestError instanceof Error ? requestError.message : "Memory update failed."); } }}><h3>Edit memory</h3><input value={form.category} onChange={(event) => setForm({...form, category: event.target.value})} placeholder="Category" /><input value={form.key} onChange={(event) => setForm({...form, key: event.target.value})} placeholder="Key" /><textarea value={form.content} onChange={(event) => setForm({...form, content: event.target.value})} /><div><button type="button" className="small-button" onClick={onClose}>Cancel</button><button className="small-button primary">Save</button></div></form></div>;
}

function SettingsView({ settings, setSettings, saved, setSaved, onExport, onDeleteAll, onError }) {
  const [voice, setVoice] = useState(settings?.voice || {});
  const [memoryPolicy, setMemoryPolicy] = useState(settings?.memory_policy || {
    automatic_memory_enabled: true,
    suggestions_require_confirmation: false,
  });
  const [microphones, setMicrophones] = useState([]);
  const [microphoneStatus, setMicrophoneStatus] = useState("loading");
  const loadMicrophones = () => {
    setMicrophoneStatus("loading");
    Promise.resolve()
      .then(() => window.jarvis?.microphones())
      .then((devices) => {
        if (!Array.isArray(devices)) throw new Error("No microphone response");
        setMicrophones(devices);
        setMicrophoneStatus("ready");
      })
      .catch(() => setMicrophoneStatus("error"));
  };
  useEffect(() => {
    if (!settings) return;
    setVoice(settings.voice);
    setMemoryPolicy(settings.memory_policy);
    loadMicrophones();
  }, [settings]);
  if (!settings) return <p className="muted">Loading settings...</p>;
  const updateVoice = (key, value) => setVoice((current) => ({ ...current, [key]: value }));
  const save = async () => {
    try {
      const [updated, voiceSettings] = await Promise.all([
        window.jarvis?.updateSettings({ approved_directories: settings.approved_directories }),
        window.jarvis?.updateVoiceSettings(voice),
      ]);
      setSettings({ ...updated, voice: voiceSettings });
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (requestError) {
      onError(requestError instanceof Error ? requestError.message : "Settings could not be saved.");
    }
  };
  const saveMemoryPolicy = async () => {
    try {
      const updated = await window.jarvis?.updateMemorySettings(memoryPolicy);
      setSettings((current) => ({ ...current, memory_policy: updated }));
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (requestError) {
      onError(requestError instanceof Error ? requestError.message : "Memory policy could not be saved.");
    }
  };
  const storage = settings.storage || {};
  return <>
    <SectionHeading title="Settings" description="Local assistant, privacy, and storage controls." />
    <div className="settings-card">
      <label>LLM model<input value={settings.model} readOnly /></label>
      <label>Groq API key<input value={settings.api_key_configured ? "Configured in backend/.env" : "Not configured"} readOnly /></label>
      <label>Approved directories<input value={settings.approved_directories} onChange={(event) => setSettings({...settings, approved_directories: event.target.value})} placeholder="C:\Users\you\Documents;C:\Users\you\Projects" /></label>
      <div className="settings-row"><span>Wake word<small>{settings.voice.wake_word_status}</small></span><span>Push-to-talk<small>Ctrl + Shift + M</small></span></div>
      <h3>Memory policy</h3>
      <label><span>Automatic low-risk memory<input type="checkbox" checked={memoryPolicy.automatic_memory_enabled} onChange={(event) => setMemoryPolicy({ ...memoryPolicy, automatic_memory_enabled: event.target.checked })} /></span></label>
      <label><span>Require approval for every suggestion<input type="checkbox" checked={memoryPolicy.suggestions_require_confirmation} onChange={(event) => setMemoryPolicy({ ...memoryPolicy, suggestions_require_confirmation: event.target.checked })} /></span></label>
      <button className="small-button primary" type="button" onClick={saveMemoryPolicy}>{saved ? "Saved" : "Save memory policy"}</button>
      <h3>Storage and privacy</h3>
      <p>Database encryption: <b>{storage.encrypted ? "Enabled" : "Disabled"}</b> · Key protection: {storage.key_protection || "Unavailable"}</p>
      <p className="muted">The database is encrypted at rest. Imported files, documents, exports, and backups are not covered by database encryption; local file access is restricted where supported.</p>
      {storage.warning && <p className="chat-error">{storage.warning}</p>}
      <small>Database: {storage.database_path}</small>
      {storage.recovery_backup_path && <small>Recovery backup: {storage.recovery_backup_path}</small>}
      {storage.legacy_plaintext_paths?.map((path) => <small key={path}>Legacy plaintext copy retained: {path}</small>)}
      <div className="settings-row"><button className="small-button" type="button" onClick={onExport}><Download size={13}/> Export personal data</button><button className="small-button danger" type="button" onClick={onDeleteAll}>Delete all personal data</button></div>
      <p className="muted">Deleting personal data preserves conversation history. Downloaded exports and approved documents outside JARVIS need manual deletion.</p>
      <h3>Voice</h3>
      <label><span>Enable voice input <input type="checkbox" checked={voice.input_enabled} onChange={(event) => updateVoice("input_enabled", event.target.checked)} /></span></label>
      <label><span>Enable voice output <input type="checkbox" checked={voice.output_enabled} onChange={(event) => updateVoice("output_enabled", event.target.checked)} /></span></label>
      <label>Microphone<select value={voice.microphone_id} onChange={(event) => updateVoice("microphone_id", event.target.value)}><option value="">Default microphone</option>{microphones.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
      {microphoneStatus === "loading" && <span className="muted">Loading microphones...</span>}
      {microphoneStatus === "error" && <span className="muted">Microphone devices could not be loaded. <button className="small-button" type="button" onClick={loadMicrophones}>Retry</button></span>}
      <label>Recognition language<input value={voice.language} onChange={(event) => updateVoice("language", event.target.value)} placeholder="Automatic detection" /></label>
      <label>TTS voice<input value={voice.tts_voice} onChange={(event) => updateVoice("tts_voice", event.target.value)} /></label>
      <div className="settings-row"><label>Speech rate<input value={voice.tts_rate} onChange={(event) => updateVoice("tts_rate", event.target.value)} /></label><label>Speech volume<input value={voice.tts_volume} onChange={(event) => updateVoice("tts_volume", event.target.value)} /></label></div>
      <label>Maximum recording seconds<input type="number" min="1" max="300" value={voice.max_recording_seconds} onChange={(event) => updateVoice("max_recording_seconds", Number(event.target.value))} /></label>
      <div className="settings-row"><span>Wake-word detection<small>{voice.wake_word_available ? "Available" : "Unavailable: model required"}</small></span><button className="small-button" type="button" onClick={() => window.jarvis?.speak("Voice output is working.")}>Test voice</button></div>
      <button className="small-button primary" type="button" onClick={save}>{saved ? "Saved" : "Save voice / directory settings"}</button>
    </div>
  </>;
}
