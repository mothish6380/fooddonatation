document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".needs-validation").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!form.checkValidity()) {
        event.preventDefault();
        event.stopPropagation();
      }
      form.classList.add("was-validated");
    });
  });

  const imageInput = document.querySelector("#image");
  if (imageInput) {
    imageInput.addEventListener("change", () => {
      const file = imageInput.files && imageInput.files[0];
      if (file && file.size > 5 * 1024 * 1024) {
        imageInput.setCustomValidity("Image uploads must be 5 MB or smaller.");
      } else {
        imageInput.setCustomValidity("");
      }
    });
  }

  const captureGpsButton = document.querySelector("#capture-gps");
  const latitudeInput = document.querySelector("#gps_latitude");
  const longitudeInput = document.querySelector("#gps_longitude");
  const locationStatus = document.querySelector("#location-status");
  if (captureGpsButton && latitudeInput && longitudeInput && locationStatus) {
    captureGpsButton.addEventListener("click", () => {
      if (!navigator.geolocation) {
        locationStatus.textContent = "GPS is not supported by this browser.";
        return;
      }

      captureGpsButton.disabled = true;
      locationStatus.textContent = "Finding your location...";
      navigator.geolocation.getCurrentPosition(
        (position) => {
          latitudeInput.value = String(position.coords.latitude);
          longitudeInput.value = String(position.coords.longitude);
          locationStatus.textContent = "GPS location added to this donation.";
          captureGpsButton.disabled = false;
        },
        (error) => {
          if (error.code === error.PERMISSION_DENIED) {
            locationStatus.textContent = "Location permission was denied.";
          } else if (error.code === error.POSITION_UNAVAILABLE) {
            locationStatus.textContent = "Your location is unavailable.";
          } else {
            locationStatus.textContent = "Location lookup timed out. Please try again.";
          }
          captureGpsButton.disabled = false;
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
      );
    });
  }

  const foodSelect = document.querySelector("#donation_id");
  const quantityInput = document.querySelector("#quantity");
  const quantityHelp = document.querySelector("#quantity-help");
  if (foodSelect && quantityInput && quantityHelp) {
    foodSelect.addEventListener("change", () => {
      const option = foodSelect.selectedOptions[0];
      const available = Number(option.dataset.remaining);
      const unit = option.dataset.unit || "units";
      if (Number.isFinite(available) && available > 0) {
        quantityInput.max = String(available);
        quantityHelp.textContent = `Up to ${available} ${unit} currently available.`;
      } else {
        quantityHelp.textContent = "Choose a listing to see the available quantity.";
      }
    });
  }
});
