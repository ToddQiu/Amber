"use strict";
// The private part of the invitation travels in the form body, outside HTTP access logs.
const ticket = document.querySelector('input[name="ticket"]');
if (location.hash.length > 1) ticket.value = location.hash.slice(1);
else if (!ticket.value) location.replace("/account/login");
