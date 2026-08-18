document.addEventListener("DOMContentLoaded", () => {
    // DOM Cache
    const chatMessages = document.getElementById("chat-messages");
    const chatForm = document.getElementById("chat-form");
    const userInput = document.getElementById("user-input");
    const typingIndicator = document.getElementById("typing-indicator");
    const modelInfoLabel = document.getElementById("model-info-label");
    const btnClearSession = document.getElementById("btn-clear-session");
    
    // Analytics Card DOM fields
    const valName = document.getElementById("val-name");
    const valConfig = document.getElementById("val-config");
    const valBudget = document.getElementById("val-budget");
    const valInterest = document.getElementById("val-interest");
    const valSiteVisit = document.getElementById("val-site-visit");
    const valTimeline = document.getElementById("val-timeline");
    const valEscalation = document.getElementById("val-escalation");
    const valFollowUp = document.getElementById("val-follow-up");
    const valLanguage = document.getElementById("val-language");
    const jsonViewer = document.getElementById("json-viewer");

    // Retrieve or generate Session ID
    let sessionId = localStorage.getItem("northstar_session_id");
    if (!sessionId) {
        sessionId = "session_" + Math.random().toString(36).substring(2, 11);
        localStorage.setItem("northstar_session_id", sessionId);
    }

    // Initialize Lucide Icons
    lucide.createIcons();

    // Fetch API Health on startup
    fetchHealthStatus();

    // Event Listeners
    chatForm.addEventListener("submit", handleSendMessage);
    btnClearSession.addEventListener("click", resetSession);

    /**
     * Fetch backend health status to obtain configured LLM details
     */
    async function fetchHealthStatus() {
        try {
            const response = await fetch("/health");
            if (response.ok) {
                const data = await response.json();
                modelInfoLabel.textContent = `Model: ${data.configured_model} (${data.mode})`;
            } else {
                modelInfoLabel.textContent = "Model: Unknown Connection";
            }
        } catch (error) {
            console.error("Error fetching health status:", error);
            modelInfoLabel.textContent = "Server Offline (Mock Mode)";
        }
    }

    /**
     * Send User message to FastAPI Backend
     */
    async function handleSendMessage(e) {
        e.preventDefault();
        
        const messageText = userInput.value.trim();
        if (!messageText) return;

        // Clear input field
        userInput.value = "";

        // Append User Message to UI
        appendMessage("user", messageText);

        // Show typing indicator and scroll
        typingIndicator.style.display = "flex";
        scrollToBottom();

        try {
            const response = await fetch("/chat", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({
                    session_id: sessionId,
                    message: messageText
                })
            });

            if (!response.ok) {
                throw new Error(`API Error: Status ${response.status}`);
            }

            const data = await response.json();
            
            // Hide typing indicator
            typingIndicator.style.display = "none";

            // Append AI Response
            appendMessage("ai", data.response);

            // Update Analytics panel
            updateAnalyticsDashboard(data.analytics);

        } catch (error) {
            console.error("Chat communication failed:", error);
            typingIndicator.style.display = "none";
            appendMessage("system", "Unable to reach the advisor. Please check your connection or try resetting the session.", true);
        }
        
        scrollToBottom();
    }

    /**
     * Append a message bubble to the chat container
     */
    function appendMessage(sender, text, isError = false) {
        const messageDiv = document.createElement("div");
        messageDiv.classList.add("message", `${sender}-message`, "fade-in");
        
        if (isError) {
            messageDiv.classList.add("system-error");
        }

        const avatarDiv = document.createElement("div");
        avatarDiv.classList.add("message-avatar");
        
        const iconName = sender === "user" ? "user" : (sender === "system" ? "alert-triangle" : "bot");
        avatarDiv.innerHTML = `<i data-lucide="${iconName}"></i>`;

        const bubbleDiv = document.createElement("div");
        bubbleDiv.classList.add("message-bubble");
        
        const senderLabel = sender === "user" ? "You" : (sender === "system" ? "System Error" : "Property Consultant");
        
        // Safe formatting for multiple paragraphs or bold texts
        const formattedText = text
            .replace(/\n/g, "<br>")
            .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");

        bubbleDiv.innerHTML = `
            <strong>${senderLabel}</strong>
            <p>${formattedText}</p>
        `;

        messageDiv.appendChild(avatarDiv);
        messageDiv.appendChild(bubbleDiv);
        chatMessages.appendChild(messageDiv);
        
        // Re-run Lucide to render newly added icons
        lucide.createIcons();
    }

    /**
     * Update the Live Analytics dashboard fields and classes
     */
    function updateAnalyticsDashboard(analytics) {
        if (!analytics) return;

        // Text mappings
        valName.textContent = analytics.customer_name || "—";
        valConfig.textContent = analytics.configuration || "—";
        valBudget.textContent = analytics.budget || "—";
        valTimeline.textContent = analytics.purchase_timeline || "—";
        valLanguage.textContent = analytics.conversation_language || "—";

        // Badges: Interest Level
        valInterest.textContent = analytics.interest_level || "UNKNOWN";
        valInterest.className = "badge"; // reset classes
        if (analytics.interest_level) {
            valInterest.classList.add(analytics.interest_level);
        }

        // Badges: Site Visit Status
        valSiteVisit.textContent = analytics.site_visit_status || "NOT_REQUESTED";
        valSiteVisit.className = "badge"; // reset classes
        if (analytics.site_visit_status) {
            valSiteVisit.classList.add(analytics.site_visit_status);
        }

        // Routing Flags: Escalation
        valEscalation.textContent = analytics.human_escalation ? "YES" : "NO";
        if (analytics.human_escalation) {
            valEscalation.className = "flag-badge active-flag";
        } else {
            valEscalation.className = "flag-badge";
        }

        // Routing Flags: Follow Up
        valFollowUp.textContent = analytics.follow_up_required ? "YES" : "NO";
        if (analytics.follow_up_required) {
            valFollowUp.className = "flag-badge active-flag";
            if (analytics.follow_up_time) {
                valFollowUp.textContent = `YES (${analytics.follow_up_time})`;
            }
        } else {
            valFollowUp.className = "flag-badge";
        }

        // Pretty JSON block
        jsonViewer.textContent = JSON.stringify(analytics, null, 2);
    }

    /**
     * Clear local session memory and restart conversation
     */
    function resetSession() {
        // Generate new session ID
        sessionId = "session_" + Math.random().toString(36).substring(2, 11);
        localStorage.setItem("northstar_session_id", sessionId);

        // Reset Chat UI
        chatMessages.innerHTML = `
            <div class="message ai-message fade-in">
                <div class="message-avatar">
                    <i data-lucide="bot"></i>
                </div>
                <div class="message-bubble">
                    <strong>Property Consultant</strong>
                    <p>Namaste! Welcome to Northstar Homes. I am your property advisor for <strong>Northstar One</strong> in Sector 79, Gurugram.</p>
                    <p>We offer 2 BHK homes starting at ₹1.35 Cr and 3 BHK starting at ₹1.75 Cr. Are you interested in a 2 BHK or 3 BHK layout?</p>
                </div>
            </div>
        `;

        // Reset Dashboard
        valName.textContent = "—";
        valConfig.textContent = "—";
        valBudget.textContent = "—";
        valTimeline.textContent = "—";
        valLanguage.textContent = "—";
        
        valInterest.textContent = "UNKNOWN";
        valInterest.className = "badge";
        
        valSiteVisit.textContent = "NOT_REQUESTED";
        valSiteVisit.className = "badge";
        
        valEscalation.textContent = "NO";
        valEscalation.className = "flag-badge";
        
        valFollowUp.textContent = "NO";
        valFollowUp.className = "flag-badge";

        jsonViewer.textContent = "{}";

        // Reinitialize icons
        lucide.createIcons();
        scrollToBottom();
    }

    /**
     * Scroll messages container to the bottom
     */
    function scrollToBottom() {
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }
});
