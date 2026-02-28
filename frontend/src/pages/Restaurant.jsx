import { useEffect, useState } from "react";
import { API } from "../api";

function RestaurantList() {

  const [restaurants, setRestaurants] = useState([]);

  useEffect(() => {
    fetchRestaurants();
  }, []);

  const fetchRestaurants = async () => {

    try {

      const response = await API.get("/restaurants");

      setRestaurants(response.data);

    } catch (error) {

      console.error(error);

    }

  };

  return (

    <div>

      <h1>Restaurant Finder</h1>

      {restaurants.map((restaurant) => (

        <div key={restaurant.id} style={{
          border: "1px solid gray",
          margin: "10px",
          padding: "10px"
        }}>

          <h3>{restaurant.name}</h3>

          <p>City: {restaurant.city}</p>

          <p>Votes: {restaurant.votes}</p>

        </div>

      ))}

    </div>

  );

}

export default RestaurantList;
