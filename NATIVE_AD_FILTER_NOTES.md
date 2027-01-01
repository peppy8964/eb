# Native YouTube ad filter

Only the temporary YouTube caption tab gets request interception. The filter blocks a small allowlisted set of known advertising hosts; it deliberately does not block googlevideo.com, youtube.com, or caption APIs. YouTube in-stream ads served over video infrastructure may still appear, and this cannot be guaranteed to remove all YouTube ads. The log identifies observed player ads. No LMS routing, answer, submit or navigation code is changed.
